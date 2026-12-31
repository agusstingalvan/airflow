use std::mem::size_of;

use serde::{Deserialize, Serialize};
use windows::Win32::Foundation::POINT;
use windows::Win32::UI::Input::KeyboardAndMouse::{
    MapVirtualKeyW, SendInput, VkKeyScanW, INPUT, INPUT_0, INPUT_KEYBOARD, INPUT_MOUSE,
    KEYBDINPUT, KEYBD_EVENT_FLAGS, KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE,
    MAPVK_VK_TO_VSC, MOUSEINPUT, MOUSE_EVENT_FLAGS, MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_LEFTDOWN,
    MOUSEEVENTF_LEFTUP, MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, MOUSEEVENTF_MOVE,
    MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_WHEEL,
    VIRTUAL_KEY, VK_CONTROL, VK_LWIN, VK_MENU, VK_RWIN, VK_SHIFT,
};
use windows::Win32::UI::WindowsAndMessaging::{
    GetCursorPos, GetSystemMetrics, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN,
    SM_YVIRTUALSCREEN,
};

use crate::{decode, encode, UNKNOWN_OPERATION};

const UNKNOWN_BUTTON: &str = "unknown mouse button";
const INPUT_REJECTED: &str = "input was not delivered";
const POINTER_UNAVAILABLE: &str = "pointer position is unavailable";
const MAXIMUM_AXIS_VALUE: f64 = 65535.0;

#[derive(Deserialize)]
struct ResolveKeyRequest {
    character: String,
}

#[derive(Serialize)]
struct ResolveKeyAnswer {
    ok: bool,
    vk: u16,
    shift: bool,
    ctrl: bool,
    alt: bool,
}

#[derive(Deserialize)]
struct KeyRequest {
    vk: u16,
    down: bool,
}

#[derive(Deserialize)]
struct TextRequest {
    text: String,
}

#[derive(Serialize)]
struct PointerAnswer {
    x: i32,
    y: i32,
}

#[derive(Deserialize)]
struct MoveRequest {
    x: i32,
    y: i32,
}

#[derive(Deserialize)]
struct ButtonRequest {
    button: String,
    down: bool,
}

#[derive(Deserialize)]
struct WheelRequest {
    amount: i32,
}

pub fn dispatch(operation: &str, payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    match operation {
        "resolve_key" => answer_resolve_key(payload),
        "key" => answer_key(payload),
        "text" => answer_text(payload),
        "pointer" => answer_pointer(payload),
        "move" => answer_move(payload),
        "button" => answer_button(payload),
        "wheel" => answer_wheel(payload),
        "release" => answer_release(payload),
        _ => Err(UNKNOWN_OPERATION),
    }
}

fn answer_resolve_key(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: ResolveKeyRequest = decode(payload)?;

    let answer = match single_code_unit(&request.character) {
        Some(unit) => resolve_code_unit(unit),
        None => unavailable_key(),
    };

    encode(&answer)
}

fn single_code_unit(character: &str) -> Option<u16> {
    let mut units = character.encode_utf16();

    let unit = units.next()?;

    if units.next().is_some() {
        return None;
    }

    Some(unit)
}

fn resolve_code_unit(unit: u16) -> ResolveKeyAnswer {
    let scan = unsafe { VkKeyScanW(unit) };

    if scan < 0 {
        return unavailable_key();
    }

    let virtual_key = (scan & 0xFF) as u16;
    let modifiers = ((scan >> 8) & 0xFF) as u16;

    ResolveKeyAnswer {
        ok: true,
        vk: virtual_key,
        shift: modifiers & 0x1 != 0,
        ctrl: modifiers & 0x2 != 0,
        alt: modifiers & 0x4 != 0,
    }
}

fn unavailable_key() -> ResolveKeyAnswer {
    ResolveKeyAnswer {
        ok: false,
        vk: 0,
        shift: false,
        ctrl: false,
        alt: false,
    }
}

fn answer_key(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: KeyRequest = decode(payload)?;

    let input = keyboard_input(request.vk, key_flags(request.vk, request.down));
    send_inputs(&[input])?;

    encode(&())
}

fn answer_text(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: TextRequest = decode(payload)?;

    for unit in request.text.encode_utf16() {
        let down = keyboard_input_from_parts(0, unit, unicode_flags(false));
        let up = keyboard_input_from_parts(0, unit, unicode_flags(true));

        send_inputs(&[down, up])?;
    }

    encode(&())
}

fn keyboard_input_from_parts(vk: u16, scan: u16, flags: KEYBD_EVENT_FLAGS) -> INPUT {
    INPUT {
        r#type: INPUT_KEYBOARD,
        Anonymous: INPUT_0 {
            ki: KEYBDINPUT {
                wVk: VIRTUAL_KEY(vk),
                wScan: scan,
                dwFlags: flags,
                time: 0,
                dwExtraInfo: 0,
            },
        },
    }
}

fn unicode_flags(is_key_up: bool) -> KEYBD_EVENT_FLAGS {
    if is_key_up {
        return KEYEVENTF_UNICODE | KEYEVENTF_KEYUP;
    }

    KEYEVENTF_UNICODE
}

fn keyboard_input(vk: u16, flags: KEYBD_EVENT_FLAGS) -> INPUT {
    let scan = unsafe { MapVirtualKeyW(vk as u32, MAPVK_VK_TO_VSC) } as u16;

    keyboard_input_from_parts(vk, scan, flags)
}

fn key_flags(vk: u16, is_down: bool) -> KEYBD_EVENT_FLAGS {
    let mut flags = KEYBD_EVENT_FLAGS(0);

    if !is_down {
        flags |= KEYEVENTF_KEYUP;
    }

    if is_extended_key(vk) {
        flags |= KEYEVENTF_EXTENDEDKEY;
    }

    flags
}

fn answer_pointer(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    decode::<crate::EmptyRequest>(payload)?;

    let mut point = POINT::default();
    unsafe { GetCursorPos(&mut point) }.map_err(|_error| POINTER_UNAVAILABLE)?;

    encode(&PointerAnswer {
        x: point.x,
        y: point.y,
    })
}

fn answer_move(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: MoveRequest = decode(payload)?;

    let origin_x = unsafe { GetSystemMetrics(SM_XVIRTUALSCREEN) };
    let origin_y = unsafe { GetSystemMetrics(SM_YVIRTUALSCREEN) };
    let width = unsafe { GetSystemMetrics(SM_CXVIRTUALSCREEN) };
    let height = unsafe { GetSystemMetrics(SM_CYVIRTUALSCREEN) };

    let flags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK;
    let input = mouse_input(
        normalized_axis(request.x, origin_x, width),
        normalized_axis(request.y, origin_y, height),
        0,
        flags,
    );
    send_inputs(&[input])?;

    encode(&())
}

fn answer_button(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: ButtonRequest = decode(payload)?;

    let flags = button_flags(&request.button, request.down)?;
    let input = mouse_input(0, 0, 0, flags);
    send_inputs(&[input])?;

    encode(&())
}

fn button_flags(button: &str, is_down: bool) -> Result<MOUSE_EVENT_FLAGS, &'static str> {
    match (button, is_down) {
        ("left", true) => Ok(MOUSEEVENTF_LEFTDOWN),
        ("left", false) => Ok(MOUSEEVENTF_LEFTUP),
        ("right", true) => Ok(MOUSEEVENTF_RIGHTDOWN),
        ("right", false) => Ok(MOUSEEVENTF_RIGHTUP),
        ("middle", true) => Ok(MOUSEEVENTF_MIDDLEDOWN),
        ("middle", false) => Ok(MOUSEEVENTF_MIDDLEUP),
        _ => Err(UNKNOWN_BUTTON),
    }
}

fn answer_wheel(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: WheelRequest = decode(payload)?;

    let input = mouse_input(0, 0, request.amount as u32, MOUSEEVENTF_WHEEL);
    send_inputs(&[input])?;

    encode(&())
}

fn answer_release(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    decode::<crate::EmptyRequest>(payload)?;

    let inputs = [
        keyboard_input(VK_SHIFT.0, KEYEVENTF_KEYUP),
        keyboard_input(VK_CONTROL.0, KEYEVENTF_KEYUP),
        keyboard_input(VK_MENU.0, KEYEVENTF_KEYUP),
        keyboard_input(VK_LWIN.0, KEYEVENTF_KEYUP),
        keyboard_input(VK_RWIN.0, KEYEVENTF_KEYUP),
        mouse_input(0, 0, 0, MOUSEEVENTF_LEFTUP),
        mouse_input(0, 0, 0, MOUSEEVENTF_RIGHTUP),
        mouse_input(0, 0, 0, MOUSEEVENTF_MIDDLEUP),
    ];
    send_inputs(&inputs)?;

    encode(&())
}

fn mouse_input(dx: i32, dy: i32, data: u32, flags: MOUSE_EVENT_FLAGS) -> INPUT {
    INPUT {
        r#type: INPUT_MOUSE,
        Anonymous: INPUT_0 {
            mi: MOUSEINPUT {
                dx,
                dy,
                mouseData: data,
                dwFlags: flags,
                time: 0,
                dwExtraInfo: 0,
            },
        },
    }
}

fn send_inputs(inputs: &[INPUT]) -> Result<(), &'static str> {
    let sent = unsafe { SendInput(inputs, size_of::<INPUT>() as i32) };

    if sent as usize != inputs.len() {
        return Err(INPUT_REJECTED);
    }

    Ok(())
}

pub fn normalized_axis(position: i32, origin: i32, extent: i32) -> i32 {
    if extent <= 1 {
        return 0;
    }

    let relative = position as i64 - origin as i64;
    let last = extent as i64 - 1;

    if relative <= 0 {
        return 0;
    }

    if relative >= last {
        return 65535;
    }

    let scaled = relative as f64 * MAXIMUM_AXIS_VALUE / last as f64;

    scaled.round() as i32
}

pub fn is_extended_key(vk: u16) -> bool {
    matches!(
        vk,
        0x25 | 0x26 | 0x27 | 0x28 | 0x21 | 0x22 | 0x24 | 0x23 | 0x2D | 0x2E | 0x6F | 0x90
            | 0x5B | 0x5C | 0x5D | 0x2C | 0xA5 | 0xA3
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{INVALID_PAYLOAD, UNDECODABLE_PAYLOAD};

    #[test]
    fn normalized_axis_maps_endpoints_and_center() {
        assert_eq!(normalized_axis(-1920, -1920, 3840), 0);
        assert_eq!(normalized_axis(1919, -1920, 3840), 65535);
        assert_eq!(normalized_axis(1, 0, 4), 21845);
        assert_eq!(normalized_axis(2, 0, 4), 43690);
    }

    #[test]
    fn normalized_axis_clamps_and_handles_degenerate_extents() {
        assert_eq!(normalized_axis(-5000, -1920, 3840), 0);
        assert_eq!(normalized_axis(9000, -1920, 3840), 65535);
        assert_eq!(normalized_axis(5, 5, 1), 0);
        assert_eq!(normalized_axis(5, 5, 0), 0);
        assert_eq!(normalized_axis(0, 0, 1920), 0);
        assert_eq!(normalized_axis(1919, 0, 1920), 65535);
    }

    #[test]
    fn extended_keys_are_recognized() {
        for vk in [
            0x25, 0x26, 0x27, 0x28, 0x21, 0x22, 0x24, 0x23, 0x2D, 0x2E, 0x6F, 0x90, 0x5B, 0x5C,
            0x5D, 0x2C, 0xA5, 0xA3,
        ] {
            assert!(is_extended_key(vk), "vk {vk:#x} should be extended");
        }

        for vk in [0x41, 0x0D, 0x10] {
            assert!(!is_extended_key(vk), "vk {vk:#x} should not be extended");
        }
    }

    #[test]
    fn unknown_button_is_rejected_before_sending_input() {
        assert!(crate::dispatch("input.button", b"{\"button\":\"thumb\",\"down\":true}").is_err());
    }

    #[test]
    fn unknown_operation_is_rejected() {
        assert_eq!(crate::dispatch("input.halt", b"{}"), Err(UNKNOWN_OPERATION));
    }

    #[test]
    fn non_object_payload_is_rejected() {
        assert_eq!(crate::dispatch("input.key", b"[]"), Err(INVALID_PAYLOAD));
    }

    #[test]
    fn malformed_key_payload_is_rejected() {
        assert_eq!(
            crate::dispatch("input.key", b"{\"vk\":\"one\",\"down\":true}"),
            Err(UNDECODABLE_PAYLOAD)
        );
    }
}
