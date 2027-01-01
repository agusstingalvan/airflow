use std::ffi::c_void;
use std::mem::size_of;
use std::ptr;
use std::slice;

use windows::Win32::Foundation::{HWND, RECT};
use windows::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, GdiFlush, GetDC, GetWindowDC,
    ReleaseDC, SelectObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, HBITMAP, HDC,
    HGDIOBJ, SRCCOPY,
};
use windows::Win32::Storage::Xps::{PrintWindow, PRINT_WINDOW_FLAGS};
use windows::Win32::UI::WindowsAndMessaging::GetWindowRect;

use crate::pixels::{MAXIMUM_DIMENSION, window_frame_rect};

const PW_RENDERFULLCONTENT: PRINT_WINDOW_FLAGS = PRINT_WINDOW_FLAGS(2);

#[derive(Clone, Copy, Debug, PartialEq)]
struct CaptureRegion {
    window_width: i32,
    window_height: i32,
    offset_x: i32,
    offset_y: i32,
    width: i32,
    height: i32,
}

pub(crate) fn capture_window(hwnd: HWND) -> Option<(i32, i32, Vec<u8>)> {
    let mut window = RECT::default();
    unsafe { GetWindowRect(hwnd, &mut window).ok()? };
    let frame = window_frame_rect(hwnd)?;
    let region = capture_region(window, frame)?;

    let memory_dc = compatible_dc()?;
    let (bitmap, bits) =
        match create_capture_bitmap(memory_dc, region.window_width, region.window_height) {
            Some(created) => created,
            None => {
                unsafe {
                    let _ = DeleteDC(memory_dc);
                }
                return None;
            }
        };
    let old = unsafe { SelectObject(memory_dc, HGDIOBJ(bitmap.0)) };

    if !capture_into(
        hwnd,
        memory_dc,
        bits,
        region.window_width,
        region.window_height,
    ) {
        release_gdi(memory_dc, old, bitmap);
        return None;
    }

    let length = region.window_width as usize * region.window_height as usize * 4;
    let source = unsafe { slice::from_raw_parts(bits as *const u8, length) };
    let bytes = crop_region(source, region);
    release_gdi(memory_dc, old, bitmap);

    Some((region.width, region.height, bytes))
}

fn capture_region(window: RECT, frame: RECT) -> Option<CaptureRegion> {
    let window_width = window.right - window.left;
    let window_height = window.bottom - window.top;

    if !dimensions_are_valid(window_width, window_height) {
        return None;
    }

    let offset_x = frame.left - window.left;
    let offset_y = frame.top - window.top;
    let width = frame.right - frame.left;
    let height = frame.bottom - frame.top;

    if !dimensions_are_valid(width, height)
        || offset_x < 0
        || offset_y < 0
        || offset_x + width > window_width
        || offset_y + height > window_height
    {
        return None;
    }

    Some(CaptureRegion {
        window_width,
        window_height,
        offset_x,
        offset_y,
        width,
        height,
    })
}

fn crop_region(source: &[u8], region: CaptureRegion) -> Vec<u8> {
    let source_stride = region.window_width as usize * 4;
    let row_length = region.width as usize * 4;
    let mut bytes = Vec::with_capacity(row_length * region.height as usize);

    for row in 0..region.height as usize {
        let start =
            (region.offset_y as usize + row) * source_stride + region.offset_x as usize * 4;
        bytes.extend_from_slice(&source[start..start + row_length]);
    }

    bytes
}

pub(crate) fn dimensions_are_valid(width: i32, height: i32) -> bool {
    width > 0
        && height > 0
        && width <= MAXIMUM_DIMENSION as i32
        && height <= MAXIMUM_DIMENSION as i32
}

fn compatible_dc() -> Option<HDC> {
    unsafe {
        let screen_dc = GetDC(None);

        if screen_dc.is_invalid() {
            return None;
        }

        let memory_dc = CreateCompatibleDC(Some(screen_dc));
        ReleaseDC(None, screen_dc);

        if memory_dc.is_invalid() {
            None
        } else {
            Some(memory_dc)
        }
    }
}

fn create_capture_bitmap(hdc: HDC, width: i32, height: i32) -> Option<(HBITMAP, *mut c_void)> {
    let mut info = BITMAPINFO::default();
    info.bmiHeader = BITMAPINFOHEADER {
        biSize: size_of::<BITMAPINFOHEADER>() as u32,
        biWidth: width,
        biHeight: -height,
        biPlanes: 1,
        biBitCount: 32,
        biCompression: BI_RGB.0,
        ..Default::default()
    };
    let mut bits: *mut c_void = ptr::null_mut();
    let bitmap = unsafe {
        CreateDIBSection(Some(hdc), &info, DIB_RGB_COLORS, &mut bits, None, 0)
    }
    .ok()?;

    if bits.is_null() {
        unsafe {
            let _ = DeleteObject(HGDIOBJ(bitmap.0));
        }
        return None;
    }

    Some((bitmap, bits))
}

fn capture_into(hwnd: HWND, memory_dc: HDC, bits: *mut c_void, width: i32, height: i32) -> bool {
    let printed = unsafe { PrintWindow(hwnd, memory_dc, PW_RENDERFULLCONTENT).as_bool() };
    flush_gdi();

    if printed && !is_blank(bits, width, height) {
        return true;
    }

    let window_dc = unsafe { GetWindowDC(Some(hwnd)) };

    if window_dc.is_invalid() {
        return false;
    }

    let copied = unsafe {
        BitBlt(memory_dc, 0, 0, width, height, Some(window_dc), 0, 0, SRCCOPY).is_ok()
    };
    flush_gdi();
    unsafe {
        ReleaseDC(Some(hwnd), window_dc);
    }

    copied && !is_blank(bits, width, height)
}

fn flush_gdi() {
    unsafe {
        let _ = GdiFlush();
    }
}

fn is_blank(bits: *mut c_void, width: i32, height: i32) -> bool {
    let length = width as usize * height as usize * 4;
    let pixels = unsafe { slice::from_raw_parts(bits as *const u8, length) };

    !pixels.iter().any(|byte| *byte != 0)
}

fn release_gdi(memory_dc: HDC, old: HGDIOBJ, bitmap: HBITMAP) {
    unsafe {
        SelectObject(memory_dc, old);
        let _ = DeleteObject(HGDIOBJ(bitmap.0));
        let _ = DeleteDC(memory_dc);
    }
}

#[cfg(test)]
mod tests;
