use std::cell::Cell;
use std::fs;
use std::path::{Path, PathBuf};

use windows::Win32::System::Com::{
    CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED, CoCreateInstance, CoInitializeEx, IPersistFile,
    STGM_READ,
};
use windows::Win32::System::Registry::{
    HKEY, HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE, RegCloseKey,
};
use windows::Win32::UI::Shell::{IShellLinkW, ShellLink};
use windows::core::{Interface, PCWSTR};

use crate::apps::{AppEntry, executable_name, has_exe_ending, string_from_wide, wide};
use crate::registry::{open_key, read_registry_string, subkey_names};

const APP_PATHS_SUBKEY: &str = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths";

thread_local! {
    static COM_INITIALIZED: Cell<bool> = const { Cell::new(false) };
}

pub(crate) fn all_entries() -> Vec<AppEntry> {
    ensure_com();

    let mut entries = start_menu_entries();
    entries.extend(app_path_entries());

    entries
}

fn ensure_com() {
    COM_INITIALIZED.with(|initialized| {
        if initialized.get() {
            return;
        }

        unsafe {
            let _ = CoInitializeEx(None, COINIT_MULTITHREADED);
        }

        initialized.set(true);
    });
}

fn start_menu_entries() -> Vec<AppEntry> {
    let mut entries = Vec::new();

    for variable in ["APPDATA", "ProgramData"] {
        let Some(base) = std::env::var_os(variable) else {
            continue;
        };

        let root = PathBuf::from(base)
            .join("Microsoft")
            .join("Windows")
            .join("Start Menu")
            .join("Programs");
        let mut shortcuts = Vec::new();
        collect_shortcuts(&root, &mut shortcuts);

        for shortcut in shortcuts {
            if let Some(entry) = shortcut_entry(&shortcut) {
                entries.push(entry);
            }
        }
    }

    entries
}

fn collect_shortcuts(directory: &Path, shortcuts: &mut Vec<PathBuf>) {
    let Ok(children) = fs::read_dir(directory) else {
        return;
    };

    for child in children.flatten() {
        let path = child.path();
        let Ok(file_type) = child.file_type() else {
            continue;
        };

        if file_type.is_dir() {
            collect_shortcuts(&path, shortcuts);
        } else if file_type.is_file() && has_extension(&path, ".lnk") {
            shortcuts.push(path);
        }
    }
}

fn has_extension(path: &Path, extension: &str) -> bool {
    let Some(file_name) = path.file_name().and_then(|name| name.to_str()) else {
        return false;
    };

    strip_suffix_ignore_case(file_name, extension).is_some()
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

fn shortcut_entry(shortcut: &Path) -> Option<AppEntry> {
    let file_name = shortcut.file_name()?.to_str()?;
    let name = crate::apps::shortcut_name(file_name);

    if name.is_empty() {
        return None;
    }

    let path = resolve_shortcut(shortcut)?;

    if !has_exe_ending(&path) {
        return None;
    }

    Some(AppEntry { name, path })
}

fn resolve_shortcut(shortcut: &Path) -> Option<String> {
    let shortcut_wide = wide(&shortcut.to_string_lossy());
    let link: IShellLinkW = unsafe { CoCreateInstance(&ShellLink, None, CLSCTX_INPROC_SERVER) }.ok()?;
    let persist: IPersistFile = link.cast().ok()?;

    unsafe { persist.Load(PCWSTR(shortcut_wide.as_ptr()), STGM_READ) }.ok()?;

    let mut buffer = vec![0u16; 32768];

    unsafe { link.GetPath(&mut buffer, std::ptr::null_mut(), 0) }.ok()?;

    let path = string_from_wide(&buffer);

    if path.is_empty() { None } else { Some(path) }
}

fn app_path_entries() -> Vec<AppEntry> {
    let mut entries = Vec::new();

    for root in [HKEY_LOCAL_MACHINE, HKEY_CURRENT_USER] {
        let Some(key) = open_key(root, APP_PATHS_SUBKEY) else {
            continue;
        };

        let names = subkey_names(key);
        let _ = unsafe { RegCloseKey(key) };

        for subkey_name in names {
            if let Some(entry) = app_path_entry(root, &subkey_name) {
                entries.push(entry);
            }
        }
    }

    entries
}

fn app_path_entry(root: HKEY, subkey_name: &str) -> Option<AppEntry> {
    let subkey = format!("{}\\{}", APP_PATHS_SUBKEY, subkey_name);
    let key = open_key(root, &subkey)?;
    let path = read_registry_string(key, None);
    let _ = unsafe { RegCloseKey(key) };

    let path = path?;

    if !has_exe_ending(&path) || !Path::new(&path).exists() {
        return None;
    }

    let name = executable_name(subkey_name);

    if name.is_empty() {
        return None;
    }

    Some(AppEntry { name, path })
}
