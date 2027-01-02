use serde::Deserialize;
use windows::Win32::Foundation::{HWND, LPARAM, POINT, RECT, WPARAM};
use windows::Win32::Graphics::Gdi::ScreenToClient;
use windows::Win32::UI::Input::KeyboardAndMouse::{
    MapVirtualKeyW, MAPVK_VK_TO_VSC, VK_APPS, VK_LWIN, VK_RWIN, VK_TAB,
};
use windows::Win32::UI::WindowsAndMessaging::{
    PostMessageW, WM_CHAR, WM_KEYDOWN, WM_KEYUP, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEWHEEL,
    WM_RBUTTONDOWN, WM_RBUTTONUP,
};

use crate::input::is_extended_key;
use crate::pixels::{find_window, window_frame_rect};
use crate::{decode, encode, UNKNOWN_OPERATION};

const MK_LBUTTON: usize = 0x0001;
const MK_RBUTTON: usize = 0x0002;
const WHEEL_DATA_SHIFT: usize = 16;
const SYSTEM_KEYS: [u16; 4] = [VK_LWIN.0, VK_RWIN.0, VK_APPS.0, VK_TAB.0];
const REPEAT_COUNT: isize = 1;

#[derive(Deserialize)]
struct KeyRequest {
    pid: u32,
    vk: u16,
    down: bool,
}

#[derive(Deserialize)]
struct TextRequest {
    pid: u32,
    text: String,
}

#[derive(Deserialize)]
struct ClickRequest {
    pid: u32,
    x: i32,
    y: i32,
    button: String,
    count: u32,
}

#[derive(Deserialize)]
struct WheelRequest {
    pid: u32,
    amount: i32,
}

#[derive(Clone, Copy)]
struct Button {
    down_message: u32,
    up_message: u32,
    down_wparam: usize,
}

pub fn dispatch(operation: &str, payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    match operation {
        "key" => answer_key(payload),
        "text" => answer_text(payload),
        "click" => answer_click(payload),
        "wheel" => answer_wheel(payload),
        _ => Err(UNKNOWN_OPERATION),
    }
}

fn answer_key(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: KeyRequest = decode(payload)?;

    encode(&post_key(&request))
}

fn answer_text(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: TextRequest = decode(payload)?;

    encode(&post_text(&request))
}

fn answer_click(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: ClickRequest = decode(payload)?;

    encode(&post_click(&request))
}

fn answer_wheel(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: WheelRequest = decode(payload)?;

    encode(&post_wheel(&request))
}

/// Whether a key is a system key that is never posted to a process.
///
/// Tab is rejected because PostMessageW carries no modifier state, so Alt+Tab cannot be told
/// apart from a plain Tab.
pub fn is_system_key(vk: u16) -> bool {
    SYSTEM_KEYS.contains(&vk)
}

fn post_key(request: &KeyRequest) -> bool {
    if is_system_key(request.vk) {
        return false;
    }

    let Some(window) = window_of(request.pid) else {
        return false;
    };

    let scan = unsafe { MapVirtualKeyW(request.vk as u32, MAPVK_VK_TO_VSC) } as u16;
    let lparam = key_lparam(scan, is_extended_key(request.vk), request.down);

    post_message(
        window,
        key_message(request.down),
        WPARAM(request.vk as usize),
        lparam,
    )
}

fn post_text(request: &TextRequest) -> bool {
    let Some(window) = window_of(request.pid) else {
        return false;
    };

    request
        .text
        .encode_utf16()
        .all(|unit| post_message(window, WM_CHAR, WPARAM(unit as usize), LPARAM(1)))
}

fn post_click(request: &ClickRequest) -> bool {
    let Some(button) = button_configuration(&request.button) else {
        return false;
    };

    if request.count == 0 {
        return false;
    }

    let Some(window) = window_of(request.pid) else {
        return false;
    };

    let Some(client) = screen_to_client(window, request.x, request.y) else {
        return false;
    };

    let lparam = client_lparam(client);

    (0..request.count).all(|_| {
        post_message(
            window,
            button.down_message,
            WPARAM(button.down_wparam),
            lparam,
        ) && post_message(window, button.up_message, WPARAM(0), lparam)
    })
}

fn post_wheel(request: &WheelRequest) -> bool {
    let Some(window) = window_of(request.pid) else {
        return false;
    };

    let Some(rect) = window_frame_rect(window) else {
        return false;
    };

    let center = rect_center(rect);

    post_message(
        window,
        WM_MOUSEWHEEL,
        wheel_wparam(request.amount),
        make_lparam(center.x, center.y),
    )
}

fn window_of(pid: u32) -> Option<HWND> {
    find_window(pid).map(|(window, _frame)| window)
}

fn screen_to_client(window: HWND, x: i32, y: i32) -> Option<POINT> {
    let mut point = POINT { x, y };

    if unsafe { ScreenToClient(window, &mut point) }.as_bool() {
        Some(point)
    } else {
        None
    }
}

fn post_message(window: HWND, message: u32, wparam: WPARAM, lparam: LPARAM) -> bool {
    unsafe { PostMessageW(Some(window), message, wparam, lparam) }.is_ok()
}

fn key_message(is_down: bool) -> u32 {
    if is_down {
        WM_KEYDOWN
    } else {
        WM_KEYUP
    }
}

/// Build the lParam of a key message from its scan code, extended flag and direction.
pub fn key_lparam(scan: u16, is_extended: bool, is_down: bool) -> LPARAM {
    let mut value = REPEAT_COUNT | ((scan as isize) << 16);

    if is_extended {
        value |= 1 << 24;
    }

    if !is_down {
        value |= (1 << 30) | (1 << 31);
    }

    LPARAM((value as u32 as i32) as isize)
}

/// Build the lParam of a mouse message from a point packed into two 16-bit words.
pub fn make_lparam(x: i32, y: i32) -> LPARAM {
    let low = (x as u16) as u32;
    let high = (y as u16) as u32;

    LPARAM(((high << 16) | low) as i32 as isize)
}

/// Pack a client-area point into the lParam of a mouse message.
pub fn client_lparam(point: POINT) -> LPARAM {
    make_lparam(point.x, point.y)
}

/// Put the wheel amount in the high word of the wParam, the mouse data field.
pub fn wheel_wparam(amount: i32) -> WPARAM {
    WPARAM((amount as u16 as usize) << WHEEL_DATA_SHIFT)
}

/// The center of a rectangle, used as the screen point of a wheel message.
pub fn rect_center(rect: RECT) -> POINT {
    POINT {
        x: rect.left + (rect.right - rect.left) / 2,
        y: rect.top + (rect.bottom - rect.top) / 2,
    }
}

fn button_configuration(name: &str) -> Option<Button> {
    match name {
        "left" => Some(Button {
            down_message: WM_LBUTTONDOWN,
            up_message: WM_LBUTTONUP,
            down_wparam: MK_LBUTTON,
        }),
        "right" => Some(Button {
            down_message: WM_RBUTTONDOWN,
            up_message: WM_RBUTTONUP,
            down_wparam: MK_RBUTTON,
        }),
        _ => None,
    }
}

#[cfg(test)]
mod tests;
