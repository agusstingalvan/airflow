use std::ffi::c_void;
use std::mem::size_of;
use std::ptr;
use std::slice;

use windows::Win32::Foundation::{HWND, RECT};
use windows::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, GetDC, GetWindowDC,
    ReleaseDC, SelectObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, HBITMAP, HDC,
    HGDIOBJ, SRCCOPY,
};
use windows::Win32::Storage::Xps::{PrintWindow, PRINT_WINDOW_FLAGS};
use windows::Win32::UI::WindowsAndMessaging::GetWindowRect;

use crate::pixels::{MAXIMUM_DIMENSION, rect_to_frame};

const PW_RENDERFULLCONTENT: PRINT_WINDOW_FLAGS = PRINT_WINDOW_FLAGS(2);

pub(crate) fn capture_window(hwnd: HWND) -> Option<(i32, i32, Vec<u8>)> {
    let mut rect = RECT::default();
    unsafe { GetWindowRect(hwnd, &mut rect).ok()? };
    let frame = rect_to_frame(rect);
    let (width, height) = (frame[2], frame[3]);

    if !dimensions_are_valid(width, height) {
        return None;
    }

    let memory_dc = compatible_dc()?;
    let (bitmap, bits) = match create_capture_bitmap(memory_dc, width, height) {
        Some(created) => created,
        None => {
            unsafe {
                let _ = DeleteDC(memory_dc);
            }
            return None;
        }
    };
    let old = unsafe { SelectObject(memory_dc, HGDIOBJ(bitmap.0)) };

    if !capture_into(hwnd, memory_dc, bits, width, height) {
        release_gdi(memory_dc, old, bitmap);
        return None;
    }

    let length = width as usize * height as usize * 4;
    let bytes = unsafe { slice::from_raw_parts(bits as *const u8, length) }.to_vec();
    release_gdi(memory_dc, old, bitmap);

    Some((width, height, bytes))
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
    unsafe {
        ReleaseDC(Some(hwnd), window_dc);
    }

    copied && !is_blank(bits, width, height)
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
