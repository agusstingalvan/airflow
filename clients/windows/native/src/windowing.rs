use windows::Win32::Foundation::{CloseHandle, HWND, LPARAM};
use windows::Win32::System::Threading::{
    OpenProcess, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION,
    QueryFullProcessImageNameW,
};
use windows::Win32::System::Variant::VARIANT;
use windows::Win32::UI::Accessibility::{
    IUIAutomation, IUIAutomationElement, TreeScope_Subtree, UIA_ControlTypePropertyId,
};
use windows::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetForegroundWindow, GetWindowTextLengthW, GetWindowTextW,
    GetWindowThreadProcessId, IsWindowVisible,
};
use windows::core::{BOOL, PWSTR};

use crate::uia::intern_element;

pub(crate) const MENU_BAR_CONTROL_TYPE: i32 = 50010;

pub fn foreground_pid() -> Option<u32> {
    let hwnd = unsafe { GetForegroundWindow() };

    if hwnd.is_invalid() {
        return None;
    }

    window_process_id(hwnd)
}

pub fn process_image_path(pid: u32) -> String {
    let Ok(handle) = (unsafe {
        OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid)
    }) else {
        return String::new();
    };

    let mut buffer = vec![0u16; 32768];
    let mut length = buffer.len() as u32;
    let result = unsafe {
        QueryFullProcessImageNameW(
            handle,
            PROCESS_NAME_WIN32,
            PWSTR(buffer.as_mut_ptr()),
            &mut length,
        )
    };
    let _ = unsafe { CloseHandle(handle) };

    if result.is_err() {
        return String::new();
    }

    String::from_utf16_lossy(&buffer[..length as usize])
}

pub fn executable_file_name(path: &str) -> String {
    path.rsplit(['\\', '/'])
        .next()
        .unwrap_or("")
        .to_string()
}

pub fn executable_stem(path: &str) -> String {
    let name = executable_file_name(path);
    let length = name.len();

    if length >= 4
        && name
            .get(length - 4..)
            .is_some_and(|suffix| suffix.eq_ignore_ascii_case(".exe"))
    {
        return name.get(..length - 4).unwrap_or("").to_string();
    }

    name
}

pub(crate) fn focused_window_handle(automation: &IUIAutomation, pid: u32) -> Option<u64> {
    let foreground = unsafe { GetForegroundWindow() };

    if !foreground.is_invalid() && window_process_id(foreground) == Some(pid) {
        if let Some(element) = element_from_handle(automation, foreground) {
            return Some(intern_element(&element));
        }
    }

    let hwnd = *top_level_windows(pid).first()?;
    let element = element_from_handle(automation, hwnd)?;

    Some(intern_element(&element))
}

pub(crate) fn main_window_handle(automation: &IUIAutomation, pid: u32) -> Option<u64> {
    main_window(automation, pid).map(|window| intern_element(&window))
}

pub(crate) fn window_handles(automation: &IUIAutomation, pid: u32) -> Vec<u64> {
    top_level_windows(pid)
        .into_iter()
        .filter_map(|hwnd| element_from_handle(automation, hwnd))
        .map(|element| intern_element(&element))
        .collect()
}

pub(crate) fn focused_element_handle(automation: &IUIAutomation, pid: u32) -> Option<u64> {
    focused_element(automation, pid).map(|element| intern_element(&element))
}

pub(crate) fn menu_bar_handle(automation: &IUIAutomation, pid: u32) -> Option<u64> {
    menu_bar(automation, pid).map(|bar| intern_element(&bar))
}

fn element_from_handle(automation: &IUIAutomation, hwnd: HWND) -> Option<IUIAutomationElement> {
    unsafe { automation.ElementFromHandle(hwnd) }.ok()
}

fn main_window(automation: &IUIAutomation, pid: u32) -> Option<IUIAutomationElement> {
    let windows = top_level_windows(pid);
    let titled = windows
        .iter()
        .copied()
        .find(|hwnd| !window_title(*hwnd).is_empty());
    let hwnd = titled.or_else(|| windows.first().copied())?;

    element_from_handle(automation, hwnd)
}

fn focused_element(automation: &IUIAutomation, pid: u32) -> Option<IUIAutomationElement> {
    let element = unsafe { automation.GetFocusedElement() }.ok()?;
    let element_pid = unsafe { element.CurrentProcessId() }.ok()?;

    if u32::try_from(element_pid).ok()? != pid {
        return None;
    }

    Some(element)
}

fn menu_bar(automation: &IUIAutomation, pid: u32) -> Option<IUIAutomationElement> {
    let window = main_window(automation, pid)?;
    let property: VARIANT = MENU_BAR_CONTROL_TYPE.into();
    let condition = unsafe {
        automation.CreatePropertyCondition(UIA_ControlTypePropertyId, &property)
    }
    .ok()?;

    unsafe { window.FindFirst(TreeScope_Subtree, &condition) }.ok()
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

fn window_title(hwnd: HWND) -> String {
    let length = unsafe { GetWindowTextLengthW(hwnd) };

    if length <= 0 {
        return String::new();
    }

    let mut buffer = vec![0u16; length as usize + 1];
    let copied = unsafe { GetWindowTextW(hwnd, &mut buffer) };

    if copied <= 0 {
        return String::new();
    }

    String::from_utf16_lossy(&buffer[..copied as usize])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn executable_file_name_uses_windows_and_posix_separators() {
        assert_eq!(executable_file_name("C:\\Windows\\notepad.exe"), "notepad.exe");
        assert_eq!(executable_file_name("/usr/bin/tool"), "tool");
        assert_eq!(executable_file_name("plain.exe"), "plain.exe");
        assert_eq!(executable_file_name(""), "");
    }

    #[test]
    fn executable_stem_strips_exe_case_insensitively() {
        assert_eq!(executable_stem("C:\\Windows\\notepad.exe"), "notepad");
        assert_eq!(executable_stem("C:\\Apps\\Scratch.EXE"), "Scratch");
        assert_eq!(executable_stem("C:\\Apps\\.exe"), "");
        assert_eq!(executable_stem("C:\\Apps\\tool"), "tool");
    }
}
