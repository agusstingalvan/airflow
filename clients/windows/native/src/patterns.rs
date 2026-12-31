use serde_json::Value;
use windows::Win32::UI::Accessibility::{
    ExpandCollapseState_Collapsed, ExpandCollapseState_Expanded, IUIAutomationElement,
    IUIAutomationExpandCollapsePattern, IUIAutomationInvokePattern, IUIAutomationRangeValuePattern,
    IUIAutomationScrollItemPattern, IUIAutomationSelectionItemPattern, IUIAutomationTogglePattern,
    IUIAutomationValuePattern, UIA_ExpandCollapsePatternId, UIA_InvokePatternId,
    UIA_RangeValuePatternId, UIA_ScrollItemPatternId, UIA_SelectionItemPatternId,
    UIA_TogglePatternId, UIA_ValuePatternId,
};
use windows::core::BSTR;

use crate::attributes::control_type;

pub(crate) fn element_value(element: &IUIAutomationElement) -> Value {
    if let Some(pattern) = value_pattern(element) {
        return match unsafe { pattern.CurrentValue() } {
            Ok(value) => Value::String(value.to_string()),
            Err(_) => Value::Null,
        };
    }

    if let Ok(pattern) = unsafe {
        element.GetCurrentPatternAs::<IUIAutomationRangeValuePattern>(UIA_RangeValuePatternId)
    } {
        return match unsafe { pattern.CurrentValue() } {
            Ok(value) => number_value(value),
            Err(_) => Value::Null,
        };
    }

    if let Ok(pattern) =
        unsafe { element.GetCurrentPatternAs::<IUIAutomationTogglePattern>(UIA_TogglePatternId) }
    {
        return match unsafe { pattern.CurrentToggleState() } {
            Ok(state) => Value::from(state.0),
            Err(_) => Value::Null,
        };
    }

    Value::Null
}

pub(crate) fn link_url(element: &IUIAutomationElement) -> Value {
    let control_type = control_type(element);

    if control_type != Some(crate::attributes::HYPERLINK_CONTROL_TYPE)
        && control_type != Some(crate::attributes::DOCUMENT_CONTROL_TYPE)
    {
        return Value::Null;
    }

    let Some(pattern) = value_pattern(element) else {
        return Value::Null;
    };

    match unsafe { pattern.CurrentValue() } {
        Ok(value) => Value::String(value.to_string()),
        Err(_) => Value::Null,
    }
}

pub(crate) fn expanded_value(element: &IUIAutomationElement) -> Value {
    let Ok(pattern) = (unsafe {
        element.GetCurrentPatternAs::<IUIAutomationExpandCollapsePattern>(
            UIA_ExpandCollapsePatternId,
        )
    }) else {
        return Value::Null;
    };

    match unsafe { pattern.CurrentExpandCollapseState() } {
        Ok(state) if state.0 == ExpandCollapseState_Expanded.0 => Value::Bool(true),
        Ok(state) if state.0 == ExpandCollapseState_Collapsed.0 => Value::Bool(false),
        _ => Value::Null,
    }
}

pub(crate) fn selected_value(element: &IUIAutomationElement) -> Value {
    let Ok(pattern) = (unsafe {
        element.GetCurrentPatternAs::<IUIAutomationSelectionItemPattern>(
            UIA_SelectionItemPatternId,
        )
    }) else {
        return Value::Null;
    };

    match unsafe { pattern.CurrentIsSelected() } {
        Ok(value) => Value::Bool(value.as_bool()),
        Err(_) => Value::Null,
    }
}

pub(crate) fn focus(element: &IUIAutomationElement) -> i32 {
    result_code(unsafe { element.SetFocus() })
}

pub(crate) fn set_value(element: &IUIAutomationElement, text: &str) -> i32 {
    let Some(pattern) = value_pattern(element) else {
        return 1;
    };

    result_code(unsafe { pattern.SetValue(&BSTR::from(text)) })
}

pub(crate) fn set_expanded(element: &IUIAutomationElement, expand: bool) -> i32 {
    let Ok(pattern) = (unsafe {
        element.GetCurrentPatternAs::<IUIAutomationExpandCollapsePattern>(
            UIA_ExpandCollapsePatternId,
        )
    }) else {
        return 1;
    };

    if expand {
        return result_code(unsafe { pattern.Expand() });
    }

    result_code(unsafe { pattern.Collapse() })
}

pub(crate) fn select_item(element: &IUIAutomationElement) -> i32 {
    let Ok(pattern) = (unsafe {
        element.GetCurrentPatternAs::<IUIAutomationSelectionItemPattern>(
            UIA_SelectionItemPatternId,
        )
    }) else {
        return 1;
    };

    result_code(unsafe { pattern.Select() })
}

pub(crate) fn invoke(element: &IUIAutomationElement) -> i32 {
    let Ok(pattern) =
        (unsafe { element.GetCurrentPatternAs::<IUIAutomationInvokePattern>(UIA_InvokePatternId) })
    else {
        return 1;
    };

    result_code(unsafe { pattern.Invoke() })
}

pub(crate) fn scroll_into_view(element: &IUIAutomationElement) -> i32 {
    let Ok(pattern) = (unsafe {
        element.GetCurrentPatternAs::<IUIAutomationScrollItemPattern>(UIA_ScrollItemPatternId)
    }) else {
        return 1;
    };

    result_code(unsafe { pattern.ScrollIntoView() })
}

pub(crate) fn has_invoke(element: &IUIAutomationElement) -> bool {
    unsafe { element.GetCurrentPatternAs::<IUIAutomationInvokePattern>(UIA_InvokePatternId) }
        .is_ok()
}

pub(crate) fn has_scroll_item(element: &IUIAutomationElement) -> bool {
    unsafe {
        element.GetCurrentPatternAs::<IUIAutomationScrollItemPattern>(UIA_ScrollItemPatternId)
    }
    .is_ok()
}

pub(crate) fn has_expand_collapse(element: &IUIAutomationElement) -> bool {
    unsafe {
        element.GetCurrentPatternAs::<IUIAutomationExpandCollapsePattern>(
            UIA_ExpandCollapsePatternId,
        )
    }
    .is_ok()
}

fn number_value(number: f64) -> Value {
    serde_json::Number::from_f64(number)
        .map(Value::Number)
        .unwrap_or(Value::Null)
}

fn value_pattern(element: &IUIAutomationElement) -> Option<IUIAutomationValuePattern> {
    unsafe { element.GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId) }.ok()
}

fn result_code(result: windows::core::Result<()>) -> i32 {
    match result {
        Ok(()) => 0,
        Err(_) => 1,
    }
}
