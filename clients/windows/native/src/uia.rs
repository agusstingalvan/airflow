use std::cell::Cell;
use std::collections::HashMap;
use std::sync::{LazyLock, Mutex, MutexGuard};

use serde_json::Value;
use windows::Win32::Foundation::POINT;
use windows::Win32::System::Com::{
    CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED, CoCreateInstance, CoInitializeEx,
};
use windows::Win32::UI::Accessibility::{CUIAutomation, IUIAutomation, IUIAutomationElement};

use crate::{attributes, patterns};

pub use crate::windowing::{
    executable_file_name, executable_stem, foreground_pid, process_image_path,
};

pub const MAXIMUM_HANDLES: usize = 50_000;

#[derive(Clone)]
pub enum Entry {
    Element(IUIAutomationElement),
    App(u32),
}

// COM interface pointers are only used while the UIA mutex is held.
unsafe impl Send for Entry {}

struct SharedAutomation(IUIAutomation);

unsafe impl Send for SharedAutomation {}

struct Registry {
    next_id: u64,
    entries: HashMap<u64, Entry>,
}

static REGISTRY: LazyLock<Mutex<Registry>> = LazyLock::new(|| {
    Mutex::new(Registry {
        next_id: 1,
        entries: HashMap::new(),
    })
});

static UIA_LOCK: Mutex<()> = Mutex::new(());
static AUTOMATION: Mutex<Option<SharedAutomation>> = Mutex::new(None);

thread_local! {
    static COM_INITIALIZED: Cell<bool> = const { Cell::new(false) };
}

fn lock_registry() -> MutexGuard<'static, Registry> {
    REGISTRY
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn lock_uia() -> MutexGuard<'static, ()> {
    UIA_LOCK
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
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

fn automation() -> Option<IUIAutomation> {
    let mut slot = AUTOMATION
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());

    if slot.is_none() {
        let created: windows::core::Result<IUIAutomation> =
            unsafe { CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER) };

        if let Ok(created) = created {
            *slot = Some(SharedAutomation(created));
        }
    }

    slot.as_ref().map(|shared| shared.0.clone())
}

pub fn with_automation<T>(work: impl FnOnce(&IUIAutomation) -> T) -> Option<T> {
    ensure_com();
    let _guard = lock_uia();
    let automation = automation()?;

    Some(work(&automation))
}

fn insert_entry(entry: Entry) -> u64 {
    let mut registry = lock_registry();

    if registry.entries.len() >= MAXIMUM_HANDLES {
        registry.entries.clear();
    }

    let id = registry.next_id;
    registry.next_id = registry.next_id.wrapping_add(1);

    if registry.next_id == 0 {
        registry.next_id = 1;
    }

    registry.entries.insert(id, entry);
    id
}

pub fn intern_element(element: &IUIAutomationElement) -> u64 {
    insert_entry(Entry::Element(element.clone()))
}

pub fn intern_app(pid: u32) -> u64 {
    insert_entry(Entry::App(pid))
}

pub fn lookup(handle: u64) -> Option<Entry> {
    lock_registry().entries.get(&handle).cloned()
}

pub fn has_entry(handle: u64) -> bool {
    lock_registry().entries.contains_key(&handle)
}

pub fn attrs(
    automation: &IUIAutomation,
    handle: u64,
    names: &[String],
) -> HashMap<String, Value> {
    let mut answer = HashMap::new();

    for name in names {
        answer.insert(name.clone(), attr_raw(automation, handle, name));
    }

    answer
}

pub fn attr_raw(automation: &IUIAutomation, handle: u64, name: &str) -> Value {
    if handle == 0 {
        return attributes::systemwide_attr(name);
    }

    match lookup(handle) {
        Some(Entry::Element(element)) => attributes::element_attr(automation, &element, name),
        Some(Entry::App(pid)) => attributes::app_attr(automation, pid, name),
        None => Value::Null,
    }
}

pub fn pid_of(handle: u64) -> Option<u32> {
    match lookup(handle)? {
        Entry::App(pid) => Some(pid),
        Entry::Element(element) => {
            ensure_com();
            let _guard = lock_uia();
            let pid = unsafe { element.CurrentProcessId() }.ok()?;

            u32::try_from(pid).ok()
        }
    }
}

pub fn set_attr(handle: u64, name: &str, value: &Value) -> i32 {
    let Some(Entry::Element(element)) = lookup(handle) else {
        return 1;
    };

    match name {
        "AXFocused" if value.as_bool() == Some(true) => patterns::focus(&element),
        "AXValue" => match value.as_str() {
            Some(text) => patterns::set_value(&element, text),
            None => 1,
        },
        "AXExpanded" => match value.as_bool() {
            Some(expanded) => patterns::set_expanded(&element, expanded),
            None => 1,
        },
        "AXSelected" if value.as_bool() == Some(true) => patterns::select_item(&element),
        _ => 1,
    }
}

pub fn perform(handle: u64, action: &str) -> i32 {
    let Some(Entry::Element(element)) = lookup(handle) else {
        return 1;
    };

    match action {
        "AXPress" => patterns::invoke(&element),
        "AXScrollToVisible" => patterns::scroll_into_view(&element),
        "AXShowMenu" => patterns::set_expanded(&element, true),
        _ => 1,
    }
}

pub fn actions(handle: u64) -> Vec<String> {
    let Some(Entry::Element(element)) = lookup(handle) else {
        return Vec::new();
    };

    let mut names = Vec::new();

    if patterns::has_invoke(&element) {
        names.push("AXPress".to_string());
    }

    if patterns::has_scroll_item(&element) {
        names.push("AXScrollToVisible".to_string());
    }

    if patterns::has_expand_collapse(&element) {
        names.push("AXShowMenu".to_string());
    }

    names
}

pub fn element_at(automation: &IUIAutomation, handle: u64, x: i32, y: i32) -> Option<u64> {
    let expected_pid = match lookup(handle)? {
        Entry::App(pid) => pid,
        Entry::Element(element) => {
            let pid = unsafe { element.CurrentProcessId() }.ok()?;
            u32::try_from(pid).ok()?
        }
    };

    let found = unsafe { automation.ElementFromPoint(POINT { x, y }) }.ok()?;
    let found_pid = unsafe { found.CurrentProcessId() }.ok()?;

    if u32::try_from(found_pid).ok()? != expected_pid {
        return None;
    }

    Some(intern_element(&found))
}
