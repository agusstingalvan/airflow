use std::path::Path;

use windows::Win32::Foundation::{ERROR_SUCCESS, E_POINTER, S_FALSE};
use windows::Win32::System::Registry::{
    HKEY, HKEY_CLASSES_ROOT, HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE, KEY_READ, REG_SZ,
    REG_VALUE_TYPE, RegCloseKey, RegEnumKeyExW, RegOpenKeyExW, RegQueryValueExW,
};
use windows::Win32::UI::Shell::{ASSOCF_NONE, ASSOCSTR_EXECUTABLE, AssocQueryStringW};
use windows::core::{PCWSTR, PWSTR};

use crate::apps::{parse_command_executable, string_from_wide, wide};

const URL_ASSOCIATIONS_SUBKEY: &str =
    "Software\\Microsoft\\Windows\\Shell\\Associations\\UrlAssociations\\http\\UserChoice";
const HTTP_COMMAND_SUBKEY: &str = "http\\shell\\open\\command";

pub(crate) fn default_browser_path() -> Option<String> {
    let command = read_prog_id().and_then(|prog_id| {
        let subkey = format!("{}\\shell\\open\\command", prog_id);
        read_registry_default(HKEY_CLASSES_ROOT, &subkey)
    });
    let command = command
        .or_else(|| read_registry_default(HKEY_CLASSES_ROOT, HTTP_COMMAND_SUBKEY))?;

    let executable = parse_command_executable(&command);

    if executable.is_empty() || !Path::new(&executable).exists() {
        return None;
    }

    Some(executable)
}

fn read_prog_id() -> Option<String> {
    let key = open_key(HKEY_CURRENT_USER, URL_ASSOCIATIONS_SUBKEY)?;
    let value = read_registry_string(key, Some("ProgId"));
    let _ = unsafe { RegCloseKey(key) };

    value
}

fn read_registry_default(root: HKEY, subkey: &str) -> Option<String> {
    let key = open_key(root, subkey)?;
    let value = read_registry_string(key, None);
    let _ = unsafe { RegCloseKey(key) };

    value
}

pub(crate) fn open_key(root: HKEY, subkey: &str) -> Option<HKEY> {
    let wide_subkey = wide(subkey);
    let mut key = HKEY::default();
    let status = unsafe {
        RegOpenKeyExW(
            root,
            PCWSTR(wide_subkey.as_ptr()),
            None,
            KEY_READ,
            &mut key,
        )
    };

    if status == ERROR_SUCCESS {
        Some(key)
    } else {
        None
    }
}

pub(crate) fn subkey_names(key: HKEY) -> Vec<String> {
    let mut names = Vec::new();
    let mut index: u32 = 0;

    loop {
        let mut buffer = [0u16; 256];
        let mut length = buffer.len() as u32;
        let status = unsafe {
            RegEnumKeyExW(
                key,
                index,
                Some(PWSTR(buffer.as_mut_ptr())),
                &mut length,
                None,
                None,
                None,
                None,
            )
        };

        if status != ERROR_SUCCESS {
            break;
        }

        names.push(String::from_utf16_lossy(&buffer[..length as usize]));
        index += 1;
    }

    names
}

pub(crate) fn read_registry_string(key: HKEY, value_name: Option<&str>) -> Option<String> {
    let wide_name = value_name.map(wide);
    let name = match &wide_name {
        Some(name) => PCWSTR(name.as_ptr()),
        None => PCWSTR::null(),
    };

    let mut value_type = REG_VALUE_TYPE::default();
    let mut size: u32 = 0;
    let status = unsafe {
        RegQueryValueExW(
            key,
            name,
            None,
            Some(&mut value_type),
            None,
            Some(&mut size),
        )
    };

    if status != ERROR_SUCCESS || value_type != REG_SZ || size == 0 {
        return None;
    }

    let mut buffer = vec![0u16; (size as usize).div_ceil(2) + 1];
    let mut copied = size;
    let status = unsafe {
        RegQueryValueExW(
            key,
            name,
            None,
            None,
            Some(buffer.as_mut_ptr() as *mut u8),
            Some(&mut copied),
        )
    };

    if status != ERROR_SUCCESS {
        return None;
    }

    let characters = ((copied as usize).div_ceil(2)).min(buffer.len());
    let text = string_from_wide(&buffer[..characters]);

    if text.is_empty() { None } else { Some(text) }
}

pub(crate) fn default_app_for_path(path: &str) -> Option<String> {
    let extension = Path::new(path).extension()?;
    let association = format!(".{}", extension.to_string_lossy());
    let association_wide = wide(&association);

    let mut length: u32 = 0;
    let first = unsafe {
        AssocQueryStringW(
            ASSOCF_NONE,
            ASSOCSTR_EXECUTABLE,
            PCWSTR(association_wide.as_ptr()),
            PCWSTR::null(),
            None,
            &mut length,
        )
    };

    if length == 0 || (first.is_err() && first != E_POINTER && first != S_FALSE) {
        return None;
    }

    let mut buffer = vec![0u16; length as usize];
    let mut written = length;
    let second = unsafe {
        AssocQueryStringW(
            ASSOCF_NONE,
            ASSOCSTR_EXECUTABLE,
            PCWSTR(association_wide.as_ptr()),
            PCWSTR::null(),
            Some(PWSTR(buffer.as_mut_ptr())),
            &mut written,
        )
    };

    if second.is_err() {
        return None;
    }

    let characters = (written as usize).min(buffer.len());
    let executable = string_from_wide(&buffer[..characters]);

    if executable.is_empty() {
        None
    } else {
        Some(executable)
    }
}
