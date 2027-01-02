use std::ffi::c_void;
use std::mem::size_of;

use base64::Engine as _;
use serde::{Deserialize, Serialize};
use windows::Win32::Foundation::{HWND, LPARAM, RECT};
use windows::Win32::Graphics::Dwm::{DwmGetWindowAttribute, DWMWA_EXTENDED_FRAME_BOUNDS};
use windows::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetWindowRect, GetWindowTextLengthW, GetWindowThreadProcessId, IsWindow,
    IsWindowVisible,
};
use windows::core::BOOL;

use crate::capture::capture_window;
use crate::{decode, encode, UNKNOWN_OPERATION};

pub(crate) const MAXIMUM_DIMENSION: u32 = 16384;

#[derive(Deserialize)]
struct WindowRequest {
    pid: u32,
}

#[derive(Deserialize)]
struct GrabRequest {
    window: i64,
}

#[derive(Deserialize)]
struct FrameRequest {
    window: i64,
}

#[derive(Serialize)]
struct WindowAnswer {
    window: i64,
    frame: [i32; 4],
}

#[derive(Serialize)]
struct FrameAnswer {
    frame: [i32; 4],
}

#[derive(Serialize)]
struct GrabAnswer {
    width: i32,
    height: i32,
    bgra: String,
}

pub fn dispatch(operation: &str, payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    match operation {
        "window" => answer_window(payload),
        "frame" => answer_frame(payload),
        "grab" => answer_grab(payload),
        "ocr" => crate::ocr::answer_ocr(payload),
        "ocr_encoded" => crate::ocr::answer_ocr_encoded(payload),
        _ => Err(UNKNOWN_OPERATION),
    }
}

fn answer_window(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: WindowRequest = decode(payload)?;
    let answer = find_window(request.pid).map(|(window, frame)| WindowAnswer {
        window: hwnd_to_i64(window),
        frame,
    });

    encode(&answer)
}

fn answer_frame(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: FrameRequest = decode(payload)?;
    let answer = window_from_i64(request.window)
        .and_then(window_frame_pixels)
        .map(|frame| FrameAnswer { frame });

    encode(&answer)
}

fn answer_grab(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: GrabRequest = decode(payload)?;
    let answer = window_from_i64(request.window)
        .and_then(capture_window)
        .map(|(width, height, bytes)| GrabAnswer {
            width,
            height,
            bgra: base64::engine::general_purpose::STANDARD.encode(bytes),
        });

    encode(&answer)
}

fn hwnd_to_i64(window: HWND) -> i64 {
    window.0 as isize as i64
}

fn window_from_i64(value: i64) -> Option<HWND> {
    let pointer = usize::try_from(value).ok()?;

    if pointer == 0 {
        return None;
    }

    let window = HWND(pointer as *mut c_void);

    if unsafe { IsWindow(Some(window)) }.as_bool() {
        Some(window)
    } else {
        None
    }
}

pub(crate) fn find_window(pid: u32) -> Option<(HWND, [i32; 4])> {
    let windows = top_level_windows(pid);
    let mut fallback = None;

    for window in windows {
        let Some(frame) = window_frame_pixels(window) else {
            continue;
        };

        if frame[2] <= 0 || frame[3] <= 0 {
            continue;
        }

        if unsafe { GetWindowTextLengthW(window) } > 0 {
            return Some((window, frame));
        }

        if fallback.is_none() {
            fallback = Some((window, frame));
        }
    }

    fallback
}

fn top_level_windows(pid: u32) -> Vec<HWND> {
    let mut collector = WindowCollector {
        pid,
        windows: Vec::new(),
    };

    unsafe {
        let _ = EnumWindows(
            Some(collect_window),
            LPARAM(&mut collector as *mut WindowCollector as isize),
        );
    }

    collector.windows
}

struct WindowCollector {
    pid: u32,
    windows: Vec<HWND>,
}

unsafe extern "system" fn collect_window(hwnd: HWND, lparam: LPARAM) -> BOOL {
    let collector = unsafe { &mut *(lparam.0 as *mut WindowCollector) };
    let is_visible = unsafe { IsWindowVisible(hwnd) }.as_bool();

    if is_visible && window_process_id(hwnd) == Some(collector.pid) {
        collector.windows.push(hwnd);
    }

    true.into()
}

fn window_process_id(hwnd: HWND) -> Option<u32> {
    let mut pid: u32 = 0;
    let thread_id = unsafe { GetWindowThreadProcessId(hwnd, Some(&mut pid)) };

    if thread_id == 0 || pid == 0 {
        return None;
    }

    Some(pid)
}

pub(crate) fn window_frame_rect(hwnd: HWND) -> Option<RECT> {
    let mut rect = RECT::default();
    let bounds = unsafe {
        DwmGetWindowAttribute(
            hwnd,
            DWMWA_EXTENDED_FRAME_BOUNDS,
            &mut rect as *mut RECT as *mut c_void,
            size_of::<RECT>() as u32,
        )
    };

    if bounds.is_err() {
        unsafe { GetWindowRect(hwnd, &mut rect).ok()? };
    }

    Some(rect)
}

fn window_frame_pixels(hwnd: HWND) -> Option<[i32; 4]> {
    Some(rect_to_frame(window_frame_rect(hwnd)?))
}

pub(crate) fn rect_to_frame(rect: RECT) -> [i32; 4] {
    [
        rect.left,
        rect.top,
        rect.right - rect.left,
        rect.bottom - rect.top,
    ]
}

#[cfg(test)]
mod tests;
