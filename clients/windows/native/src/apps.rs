use serde::{Deserialize, Serialize};
use windows::Win32::UI::Shell::ShellExecuteW;
use windows::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;
use windows::core::PCWSTR;

use crate::{EmptyRequest, UNKNOWN_OPERATION, decode, encode};

use super::registry;
use super::startmenu;

const OPEN_OPERATION: &str = "open";

#[derive(Deserialize)]
struct LaunchRequest {
    path: String,
}

#[derive(Deserialize)]
struct DefaultForPathRequest {
    path: String,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
pub(crate) struct AppEntry {
    pub(crate) name: String,
    pub(crate) path: String,
}

pub fn dispatch(operation: &str, payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    match operation {
        "launch" => answer_launch(payload),
        "index" => answer_index(payload),
        "default_browser" => answer_default_browser(payload),
        "default_for_path" => answer_default_for_path(payload),
        _ => Err(UNKNOWN_OPERATION),
    }
}

fn answer_launch(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: LaunchRequest = decode(payload)?;

    encode(&open_app(&request.path))
}

fn answer_index(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    decode::<EmptyRequest>(payload)?;

    let mut entries = startmenu::all_entries();
    entries.sort_by(|left, right| {
        left.name
            .cmp(&right.name)
            .then_with(|| left.path.cmp(&right.path))
    });
    entries.dedup();

    encode(&entries)
}

fn answer_default_browser(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    decode::<EmptyRequest>(payload)?;

    encode(&registry::default_browser_path())
}

fn answer_default_for_path(payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    let request: DefaultForPathRequest = decode(payload)?;

    encode(&registry::default_app_for_path(&request.path))
}

fn open_app(path: &str) -> bool {
    if path.is_empty() {
        return false;
    }

    let operation = wide(OPEN_OPERATION);
    let file = wide(path);

    let result = unsafe {
        ShellExecuteW(
            None,
            PCWSTR(operation.as_ptr()),
            PCWSTR(file.as_ptr()),
            PCWSTR::null(),
            PCWSTR::null(),
            SW_SHOWNORMAL,
        )
    };

    (result.0 as isize) > 32
}

pub fn parse_command_executable(command: &str) -> String {
    let trimmed = command.trim();

    if let Some(rest) = trimmed.strip_prefix('"') {
        let end = rest.find('"').unwrap_or(rest.len());

        return rest[..end].trim().to_string();
    }

    trimmed
        .split_whitespace()
        .next()
        .unwrap_or("")
        .to_string()
}

pub fn shortcut_name(file_name: &str) -> String {
    strip_suffix_ignore_case(file_name, ".lnk")
        .unwrap_or(file_name)
        .to_string()
}

pub fn executable_name(file_name: &str) -> String {
    strip_suffix_ignore_case(file_name, ".exe")
        .unwrap_or(file_name)
        .to_string()
}

pub(crate) fn has_exe_ending(path: &str) -> bool {
    strip_suffix_ignore_case(path, ".exe").is_some()
}

fn strip_suffix_ignore_case<'a>(value: &'a str, suffix: &str) -> Option<&'a str> {
    if value.len() < suffix.len() {
        return None;
    }

    let start = value.len() - suffix.len();
    let tail = value.get(start..)?;

    if !tail.eq_ignore_ascii_case(suffix) {
        return None;
    }

    value.get(..start)
}

pub(crate) fn wide(value: &str) -> Vec<u16> {
    value.encode_utf16().chain(std::iter::once(0)).collect()
}

pub(crate) fn string_from_wide(buffer: &[u16]) -> String {
    let length = buffer
        .iter()
        .position(|&unit| unit == 0)
        .unwrap_or(buffer.len());

    String::from_utf16_lossy(&buffer[..length])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_command_keeps_a_quoted_executable_with_spaces() {
        assert_eq!(
            parse_command_executable("\"C:\\Program Files\\App\\app.exe\" --new-window \"%1\""),
            "C:\\Program Files\\App\\app.exe"
        );
    }

    #[test]
    fn parse_command_keeps_an_unquoted_executable_before_the_first_space() {
        assert_eq!(
            parse_command_executable("C:\\Windows\\notepad.exe %1"),
            "C:\\Windows\\notepad.exe"
        );
    }

    #[test]
    fn parse_command_trims_whitespace_and_answers_empty_for_nothing() {
        assert_eq!(parse_command_executable("   "), "");
        assert_eq!(parse_command_executable(""), "");
        assert_eq!(
            parse_command_executable("  \"C:\\Apps\\tool.exe\"  "),
            "C:\\Apps\\tool.exe"
        );
    }

    #[test]
    fn shortcut_name_strips_only_the_lnk_extension_regardless_of_case() {
        assert_eq!(shortcut_name("Google Chrome.lnk"), "Google Chrome");
        assert_eq!(shortcut_name("NOTAS.LNK"), "NOTAS");
        assert_eq!(shortcut_name("notes.txt"), "notes.txt");
        assert_eq!(shortcut_name("backup.lnk.lnk"), "backup.lnk");
    }

    #[test]
    fn executable_name_strips_only_the_exe_extension_regardless_of_case() {
        assert_eq!(executable_name("chrome.exe"), "chrome");
        assert_eq!(executable_name("CHROME.EXE"), "CHROME");
        assert_eq!(executable_name("chrome"), "chrome");
        assert_eq!(executable_name("tool.exe.exe"), "tool.exe");
    }

    #[test]
    fn unknown_apps_operation_is_rejected() {
        assert_eq!(
            crate::dispatch("apps.halt", b"{}"),
            Err(crate::UNKNOWN_OPERATION)
        );
    }

    #[test]
    fn non_object_apps_payload_is_rejected() {
        assert_eq!(
            crate::dispatch("apps.launch", b"[]"),
            Err(crate::INVALID_PAYLOAD)
        );
    }

    #[test]
    fn empty_launch_payload_is_rejected() {
        assert_eq!(
            crate::dispatch("apps.launch", b"{}"),
            Err(crate::UNDECODABLE_PAYLOAD)
        );
    }
}
