use std::mem::size_of;

use serde::{Deserialize, Serialize};
use windows::Win32::Foundation::POINT;
use windows::Win32::UI::Input::KeyboardAndMouse::{
    SendInput, INPUT, INPUT_0, INPUT_MOUSE, MOUSEINPUT, MOUSE_EVENT_FLAGS, MOUSEEVENTF_ABSOLUTE,
    MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP,
    MOUSEEVENTF_MOVE, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_VIRTUALDESK,
};
use windows::Win32::UI::WindowsAndMessaging::{
    GetCursorPos, GetSystemMetrics, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN,
    SM_YVIRTUALSCREEN,
};

use crate::input::normalized_axis;
use crate::{decode, encode};

const UNKNOWN_BUTTON: &str = "unknown mouse button";
const INPUT_REJECTED: &str = "input was not delivered";
const POINTER_UNAVAILABLE: &str = "pointer position is unavailable";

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

pub(crate) fn answer_pointer(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    decode::<crate::EmptyRequest>(payload)?;

    let mut point = POINT::default();
    unsafe { GetCursorPos(&mut point) }.map_err(|_error| POINTER_UNAVAILABLE)?;

    encode(&PointerAnswer {
        x: point.x,
        y: point.y,
    })
}

pub(crate) fn answer_move(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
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

pub(crate) fn answer_button(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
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

pub(crate) fn mouse_input(dx: i32, dy: i32, data: u32, flags: MOUSE_EVENT_FLAGS) -> INPUT {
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

pub(crate) fn send_inputs(inputs: &[INPUT]) -> Result<(), &'static str> {
    let sent = unsafe { SendInput(inputs, size_of::<INPUT>() as i32) };

    if sent as usize != inputs.len() {
        return Err(INPUT_REJECTED);
    }

    Ok(())
}
