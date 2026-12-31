use std::mem::size_of;
use std::sync::OnceLock;

use serde::Serialize;
use windows::Win32::Foundation::{LPARAM, RECT};
use windows::Win32::Graphics::Gdi::{
    EnumDisplayMonitors, GetMonitorInfoW, HDC, HMONITOR, MONITORINFO,
};
use windows::Win32::UI::HiDpi::{
    AreDpiAwarenessContextsEqual, GetDpiForMonitor, GetThreadDpiAwarenessContext,
    SetProcessDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, MDT_EFFECTIVE_DPI,
};
use windows::Win32::UI::WindowsAndMessaging::{
    GetSystemMetrics, MONITORINFOF_PRIMARY, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN,
    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN,
};
use windows::core::BOOL;

use crate::{decode, encode, EmptyRequest, UNKNOWN_OPERATION, VERSION};

const DEFAULT_DPI: f64 = 96.0;
const DEFAULT_SCALE: f64 = 1.0;

static DPI_AWARENESS: OnceLock<()> = OnceLock::new();

#[derive(Serialize)]
struct MonitorAnswer {
    rect: [i32; 4],
    work: [i32; 4],
    scale: f64,
    primary: bool,
}

#[derive(Serialize)]
struct MonitorsAnswer {
    #[serde(rename = "virtual")]
    virtual_rect: [i32; 4],
    monitors: Vec<MonitorAnswer>,
}

pub fn dispatch(operation: &str, payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    match operation {
        "version" => answer_version(payload),
        "dpi" => answer_dpi(payload),
        "monitors" => answer_monitors(payload),
        _ => Err(UNKNOWN_OPERATION),
    }
}

fn answer_version(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    decode::<EmptyRequest>(payload)?;

    encode(&VERSION)
}

fn answer_dpi(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    decode::<EmptyRequest>(payload)?;

    let is_aware = ensure_dpi_awareness();

    encode(&is_aware)
}

fn answer_monitors(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    decode::<EmptyRequest>(payload)?;

    ensure_dpi_awareness();

    let answer = read_desktop();

    encode(&answer)
}

fn ensure_dpi_awareness() -> bool {
    DPI_AWARENESS.get_or_init(|| unsafe {
        let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    });

    unsafe {
        AreDpiAwarenessContextsEqual(
            GetThreadDpiAwarenessContext(),
            DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
        )
        .as_bool()
    }
}

fn read_desktop() -> MonitorsAnswer {
    let virtual_rect = read_virtual_screen();
    let mut monitors: Vec<MonitorAnswer> = Vec::new();

    unsafe {
        let _ = EnumDisplayMonitors(
            None,
            None,
            Some(collect_monitor),
            LPARAM(&mut monitors as *mut Vec<MonitorAnswer> as isize),
        );
    }

    MonitorsAnswer {
        virtual_rect,
        monitors,
    }
}

fn read_virtual_screen() -> [i32; 4] {
    let x = unsafe { GetSystemMetrics(SM_XVIRTUALSCREEN) };
    let y = unsafe { GetSystemMetrics(SM_YVIRTUALSCREEN) };
    let width = unsafe { GetSystemMetrics(SM_CXVIRTUALSCREEN) };
    let height = unsafe { GetSystemMetrics(SM_CYVIRTUALSCREEN) };

    [x, y, width, height]
}

unsafe extern "system" fn collect_monitor(
    hmonitor: HMONITOR,
    _hdc: HDC,
    _rect: *mut RECT,
    lparam: LPARAM,
) -> BOOL {
    let monitors = unsafe { &mut *(lparam.0 as *mut Vec<MonitorAnswer>) };

    if let Some(monitor) = read_monitor(hmonitor) {
        monitors.push(monitor);
    }

    true.into()
}

fn read_monitor(hmonitor: HMONITOR) -> Option<MonitorAnswer> {
    let mut info = MONITORINFO {
        cbSize: size_of::<MONITORINFO>() as u32,
        ..Default::default()
    };

    if !unsafe { GetMonitorInfoW(hmonitor, &mut info) }.as_bool() {
        return None;
    }

    let scale = read_monitor_scale(hmonitor);
    let is_primary = info.dwFlags & MONITORINFOF_PRIMARY != 0;

    Some(MonitorAnswer {
        rect: rect_of(info.rcMonitor),
        work: rect_of(info.rcWork),
        scale,
        primary: is_primary,
    })
}

fn read_monitor_scale(hmonitor: HMONITOR) -> f64 {
    let mut horizontal_dpi: u32 = 0;
    let mut vertical_dpi: u32 = 0;

    let result = unsafe {
        GetDpiForMonitor(
            hmonitor,
            MDT_EFFECTIVE_DPI,
            &mut horizontal_dpi,
            &mut vertical_dpi,
        )
    };

    if result.is_err() {
        return DEFAULT_SCALE;
    }

    horizontal_dpi as f64 / DEFAULT_DPI
}

fn rect_of(rect: RECT) -> [i32; 4] {
    [
        rect.left,
        rect.top,
        rect.right - rect.left,
        rect.bottom - rect.top,
    ]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn version_operation_answers_the_handshake_integer() {
        assert_eq!(crate::dispatch("system.version", b"{}"), Ok(b"1".to_vec()));
    }

    #[test]
    fn unknown_operation_is_rejected() {
        assert_eq!(crate::dispatch("system.halt", b"{}"), Err(UNKNOWN_OPERATION));
    }

    #[test]
    fn non_object_payload_is_rejected() {
        assert_eq!(
            crate::dispatch("system.dpi", b"[]"),
            Err(crate::INVALID_PAYLOAD)
        );
    }
}
