use serde_json::{Value, json};
use windows::Win32::Foundation::RECT;
use windows::Win32::UI::Accessibility::{IUIAutomation, IUIAutomationElement, IUIAutomationElement6};
use windows::core::{BSTR, BOOL, Interface};

use crate::patterns;
use crate::roles::ax_role;
use crate::uia::{intern_app, intern_element};
use crate::windowing::MENU_BAR_CONTROL_TYPE;

pub(crate) const MENU_ITEM_CONTROL_TYPE: i32 = 50011;
pub(crate) const HYPERLINK_CONTROL_TYPE: i32 = 50005;
pub(crate) const DOCUMENT_CONTROL_TYPE: i32 = 50030;

pub(crate) fn systemwide_attr(name: &str) -> Value {
    if name != "AXFocusedApplication" {
        return Value::Null;
    }

    match crate::windowing::foreground_pid() {
        Some(pid) => Value::from(intern_app(pid)),
        None => Value::Null,
    }
}

pub(crate) fn element_attr(
    automation: &IUIAutomation,
    element: &IUIAutomationElement,
    name: &str,
) -> Value {
    match name {
        "AXRole" => control_role(automation, element),
        "AXSubrole" => password_subrole(element),
        "AXTitle" => Value::String(current_name(element).unwrap_or_default()),
        "AXDescription" => full_description(element),
        "AXHelp" => bstr_value(unsafe { element.CurrentHelpText() }),
        "AXValue" => patterns::element_value(element),
        "AXPlaceholderValue" => Value::Null,
        "AXEnabled" => bool_value(unsafe { element.CurrentIsEnabled() }),
        "AXFocused" => bool_value(unsafe { element.CurrentHasKeyboardFocus() }),
        "AXURL" => patterns::link_url(element),
        "AXFrame" => frame_value(element),
        "AXPosition" => position_value(element),
        "AXSize" => size_value(element),
        "AXChildren" => json!(child_handles(automation, element)),
        "AXParent" => parent_handle(automation, element),
        "AXVisibleRows"
        | "AXVisibleChildren"
        | "AXMenuItemCmdChar"
        | "AXMenuItemCmdModifiers"
        | "AXMenuItemCmdVirtualKey"
        | "AXMenuItemCmdGlyph"
        | "AXMenuItemMarkChar" => Value::Null,
        "AXRoleDescription" => bstr_value(unsafe { element.CurrentLocalizedControlType() }),
        "AXExpanded" => patterns::expanded_value(element),
        "AXSelected" => patterns::selected_value(element),
        _ => Value::Null,
    }
}

pub(crate) fn app_attr(automation: &IUIAutomation, pid: u32, name: &str) -> Value {
    match name {
        "AXRole" => Value::String("AXApplication".to_string()),
        "AXTitle" => Value::String(crate::windowing::executable_stem(
            &crate::windowing::process_image_path(pid),
        )),
        "AXFocusedWindow" => handle_value(crate::windowing::focused_window_handle(
            automation, pid,
        )),
        "AXMainWindow" => handle_value(crate::windowing::main_window_handle(automation, pid)),
        "AXWindows" | "AXChildren" => {
            json!(crate::windowing::window_handles(automation, pid))
        }
        "AXFocusedUIElement" => handle_value(crate::windowing::focused_element_handle(
            automation, pid,
        )),
        "AXMenuBar" => handle_value(crate::windowing::menu_bar_handle(automation, pid)),
        _ => Value::Null,
    }
}

pub(crate) fn control_type(element: &IUIAutomationElement) -> Option<i32> {
    unsafe { element.CurrentControlType() }.ok().map(|id| id.0)
}

fn handle_value(handle: Option<u64>) -> Value {
    handle.map(Value::from).unwrap_or(Value::Null)
}

fn control_role(automation: &IUIAutomation, element: &IUIAutomationElement) -> Value {
    let Some(control_type) = control_type(element) else {
        return Value::Null;
    };

    if control_type == MENU_ITEM_CONTROL_TYPE && parent_is_menu_bar(automation, element) {
        return Value::String("AXMenuBarItem".to_string());
    }

    Value::String(ax_role(control_type).to_string())
}

fn parent_is_menu_bar(automation: &IUIAutomation, element: &IUIAutomationElement) -> bool {
    let Ok(walker) = (unsafe { automation.ControlViewWalker() }) else {
        return false;
    };

    let Ok(parent) = (unsafe { walker.GetParentElement(element) }) else {
        return false;
    };

    control_type(&parent) == Some(MENU_BAR_CONTROL_TYPE)
}

fn password_subrole(element: &IUIAutomationElement) -> Value {
    let is_password = unsafe { element.CurrentIsPassword() }
        .map(|value| value.as_bool())
        .unwrap_or(false);

    if is_password {
        return Value::String("IsPassword".to_string());
    }

    Value::Null
}

fn full_description(element: &IUIAutomationElement) -> Value {
    let Ok(extended) = element.cast::<IUIAutomationElement6>() else {
        return Value::Null;
    };

    bstr_value(unsafe { extended.CurrentFullDescription() })
}

fn current_name(element: &IUIAutomationElement) -> Option<String> {
    unsafe { element.CurrentName() }
        .ok()
        .map(|name| name.to_string())
}

fn bstr_value(result: windows::core::Result<BSTR>) -> Value {
    match result {
        Ok(text) => Value::String(text.to_string()),
        Err(_) => Value::Null,
    }
}

fn bool_value(result: windows::core::Result<BOOL>) -> Value {
    match result {
        Ok(value) => Value::Bool(value.as_bool()),
        Err(_) => Value::Null,
    }
}

fn bounding_rectangle(element: &IUIAutomationElement) -> Option<RECT> {
    unsafe { element.CurrentBoundingRectangle() }.ok()
}

fn frame_value(element: &IUIAutomationElement) -> Value {
    let Some(rect) = bounding_rectangle(element) else {
        return Value::Null;
    };

    json!([
        rect.left,
        rect.top,
        rect.right - rect.left,
        rect.bottom - rect.top
    ])
}

fn position_value(element: &IUIAutomationElement) -> Value {
    let Some(rect) = bounding_rectangle(element) else {
        return Value::Null;
    };

    json!([rect.left, rect.top])
}

fn size_value(element: &IUIAutomationElement) -> Value {
    let Some(rect) = bounding_rectangle(element) else {
        return Value::Null;
    };

    json!([rect.right - rect.left, rect.bottom - rect.top])
}

fn child_handles(automation: &IUIAutomation, element: &IUIAutomationElement) -> Vec<u64> {
    let Ok(walker) = (unsafe { automation.ControlViewWalker() }) else {
        return Vec::new();
    };

    let mut handles = Vec::new();
    let mut current = unsafe { walker.GetFirstChildElement(element) }.ok();

    while let Some(child) = current {
        handles.push(intern_element(&child));
        current = unsafe { walker.GetNextSiblingElement(&child) }.ok();
    }

    handles
}

fn parent_handle(automation: &IUIAutomation, element: &IUIAutomationElement) -> Value {
    let Ok(walker) = (unsafe { automation.ControlViewWalker() }) else {
        return Value::Null;
    };

    match unsafe { walker.GetParentElement(element) } {
        Ok(parent) => Value::from(intern_element(&parent)),
        Err(_) => Value::Null,
    }
}
