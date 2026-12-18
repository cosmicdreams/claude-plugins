"""WCAG 2.1 Level A and AA success criteria, and what each kind of evidence can decide.

This table is the completeness model. Automated evidence can show that a criterion fails.
It can show a pass only where the criterion is listed in DECISIVE_CHECKS,
STANDARD_PASS or a site-wide axe pass rule. PROPOSED_PASS_CHECKS can propose a pass, which a
person confirms. Everything else waits for a person.
"""

PRINCIPLES = {"1": "Perceivable", "2": "Operable", "3": "Understandable", "4": "Robust"}

GUIDELINES = {
    "1.1": "Text Alternatives", "1.2": "Time-based Media", "1.3": "Adaptable", "1.4": "Distinguishable",
    "2.1": "Keyboard Accessible", "2.2": "Enough Time", "2.3": "Seizures and Physical Reactions",
    "2.4": "Navigable", "2.5": "Input Modalities", "3.1": "Readable", "3.2": "Predictable",
    "3.3": "Input Assistance", "4.1": "Compatible",
}

# (id, name, level, anchor in https://www.w3.org/TR/WCAG21/)
CRITERIA = [
    ("1.1.1", "Non-text Content", "A", "non-text-content"),
    ("1.2.1", "Audio-only and Video-only (Prerecorded)", "A", "audio-only-and-video-only-prerecorded"),
    ("1.2.2", "Captions (Prerecorded)", "A", "captions-prerecorded"),
    ("1.2.3", "Audio Description or Media Alternative (Prerecorded)", "A", "audio-description-or-media-alternative-prerecorded"),
    ("1.2.4", "Captions (Live)", "AA", "captions-live"),
    ("1.2.5", "Audio Description (Prerecorded)", "AA", "audio-description-prerecorded"),
    ("1.3.1", "Info and Relationships", "A", "info-and-relationships"),
    ("1.3.2", "Meaningful Sequence", "A", "meaningful-sequence"),
    ("1.3.3", "Sensory Characteristics", "A", "sensory-characteristics"),
    ("1.3.4", "Orientation", "AA", "orientation"),
    ("1.3.5", "Identify Input Purpose", "AA", "identify-input-purpose"),
    ("1.4.1", "Use of Color", "A", "use-of-color"),
    ("1.4.2", "Audio Control", "A", "audio-control"),
    ("1.4.3", "Contrast (Minimum)", "AA", "contrast-minimum"),
    ("1.4.4", "Resize Text", "AA", "resize-text"),
    ("1.4.5", "Images of Text", "AA", "images-of-text"),
    ("1.4.10", "Reflow", "AA", "reflow"),
    ("1.4.11", "Non-text Contrast", "AA", "non-text-contrast"),
    ("1.4.12", "Text Spacing", "AA", "text-spacing"),
    ("1.4.13", "Content on Hover or Focus", "AA", "content-on-hover-or-focus"),
    ("2.1.1", "Keyboard", "A", "keyboard"),
    ("2.1.2", "No Keyboard Trap", "A", "no-keyboard-trap"),
    ("2.1.4", "Character Key Shortcuts", "A", "character-key-shortcuts"),
    ("2.2.1", "Timing Adjustable", "A", "timing-adjustable"),
    ("2.2.2", "Pause, Stop, Hide", "A", "pause-stop-hide"),
    ("2.3.1", "Three Flashes or Below Threshold", "A", "three-flashes-or-below-threshold"),
    ("2.4.1", "Bypass Blocks", "A", "bypass-blocks"),
    ("2.4.2", "Page Titled", "A", "page-titled"),
    ("2.4.3", "Focus Order", "A", "focus-order"),
    ("2.4.4", "Link Purpose (In Context)", "A", "link-purpose-in-context"),
    ("2.4.5", "Multiple Ways", "AA", "multiple-ways"),
    ("2.4.6", "Headings and Labels", "AA", "headings-and-labels"),
    ("2.4.7", "Focus Visible", "AA", "focus-visible"),
    ("2.5.1", "Pointer Gestures", "A", "pointer-gestures"),
    ("2.5.2", "Pointer Cancellation", "A", "pointer-cancellation"),
    ("2.5.3", "Label in Name", "A", "label-in-name"),
    ("2.5.4", "Motion Actuation", "A", "motion-actuation"),
    ("3.1.1", "Language of Page", "A", "language-of-page"),
    ("3.1.2", "Language of Parts", "AA", "language-of-parts"),
    ("3.2.1", "On Focus", "A", "on-focus"),
    ("3.2.2", "On Input", "A", "on-input"),
    ("3.2.3", "Consistent Navigation", "AA", "consistent-navigation"),
    ("3.2.4", "Consistent Identification", "AA", "consistent-identification"),
    ("3.3.1", "Error Identification", "A", "error-identification"),
    ("3.3.2", "Labels or Instructions", "A", "labels-or-instructions"),
    ("3.3.3", "Error Suggestion", "AA", "error-suggestion"),
    ("3.3.4", "Error Prevention (Legal, Financial, Data)", "AA", "error-prevention-legal-financial-data"),
    ("4.1.1", "Parsing", "A", "parsing"),
    ("4.1.2", "Name, Role, Value", "A", "name-role-value"),
    ("4.1.3", "Status Messages", "AA", "status-messages"),
]
IDS = [c[0] for c in CRITERIA]
assert len(CRITERIA) == 50 and len(set(IDS)) == 50

# axe-core rules tagged with a WCAG 2.0/2.1 A or AA success criterion (axe-core 4.10 tags).
# A violation of one of these is a failure of each listed criterion. Screaming Frog's
# Guidelines column wins when it names criteria; this map is the fallback.
AXE_RULE_SC = {
    "area-alt": ["2.4.4", "4.1.2"], "aria-allowed-attr": ["4.1.2"], "aria-braille-equivalent": ["4.1.2"],
    "aria-command-name": ["4.1.2"], "aria-conditional-attr": ["4.1.2"], "aria-deprecated-role": ["4.1.2"],
    "aria-hidden-body": ["4.1.2"], "aria-hidden-focus": ["4.1.2"], "aria-input-field-name": ["4.1.2"],
    "aria-meter-name": ["1.1.1"], "aria-progressbar-name": ["1.1.1"], "aria-prohibited-attr": ["4.1.2"],
    "aria-required-attr": ["4.1.2"], "aria-required-children": ["1.3.1"], "aria-required-parent": ["1.3.1"],
    "aria-roles": ["4.1.2"], "aria-toggle-field-name": ["4.1.2"], "aria-tooltip-name": ["4.1.2"],
    "aria-valid-attr-value": ["4.1.2"], "aria-valid-attr": ["4.1.2"], "autocomplete-valid": ["1.3.5"],
    "avoid-inline-spacing": ["1.4.12"], "blink": ["2.2.2"], "button-name": ["4.1.2"], "bypass": ["2.4.1"],
    "color-contrast": ["1.4.3"], "definition-list": ["1.3.1"], "dlitem": ["1.3.1"], "document-title": ["2.4.2"],
    "duplicate-id-aria": ["4.1.2"], "form-field-multiple-labels": ["3.3.2"], "frame-focusable-content": ["2.1.1"],
    "frame-title-unique": ["4.1.2"], "frame-title": ["4.1.2"], "html-has-lang": ["3.1.1"],
    "html-lang-valid": ["3.1.1"], "html-xml-lang-mismatch": ["3.1.1"], "image-alt": ["1.1.1"],
    "input-button-name": ["4.1.2"], "input-image-alt": ["1.1.1", "4.1.2"], "label": ["4.1.2"],
    "label-content-name-mismatch": ["2.5.3"], "link-in-text-block": ["1.4.1"], "link-name": ["2.4.4", "4.1.2"],
    "list": ["1.3.1"], "listitem": ["1.3.1"], "marquee": ["2.2.2"], "meta-refresh": ["2.2.1"],
    "meta-viewport": ["1.4.4"], "nested-interactive": ["4.1.2"], "no-autoplay-audio": ["1.4.2"],
    "object-alt": ["1.1.1"], "role-img-alt": ["1.1.1"], "scrollable-region-focusable": ["2.1.1"],
    "select-name": ["4.1.2"], "server-side-image-map": ["2.1.1"], "svg-img-alt": ["1.1.1"],
    "td-headers-attr": ["1.3.1"], "th-has-data-cells": ["1.3.1"], "valid-lang": ["3.1.2"],
    "video-caption": ["1.2.2"],
}

# Best-practice axe rules: never a failure, only a lead for a reviewer on the listed criterion.
BEST_PRACTICE_LEADS = {
    "accesskeys": "2.1.4", "tabindex": "2.4.3", "skip-link": "2.4.1", "region": "1.3.1",
    "landmark-one-main": "1.3.1", "page-has-heading-one": "1.3.1", "heading-order": "1.3.1",
    "empty-heading": "2.4.6", "empty-table-header": "1.3.1", "label-title-only": "3.3.2",
    "frame-tested": "4.1.2", "presentation-role-conflict": "4.1.2", "meta-viewport-large": "1.4.4",
    "scope-attr-valid": "1.3.1", "table-duplicate-name": "1.3.1", "aria-text": "4.1.2",
    "aria-treeitem-name": "4.1.2", "aria-dialog-name": "4.1.2", "landmark-unique": "1.3.1",
    "identical-links-same-purpose": "2.4.4", "image-redundant-alt": "1.1.1",
}

# Criteria a site-wide axe pass decides on its own: no violation of these rules on any
# crawled page, with axe confirmed to have run on every page.
AXE_SITEWIDE_PASS = {
    "3.1.1": ("html-has-lang", "html-lang-valid", "html-xml-lang-mismatch"),
}

# Criteria a passing Playwright check decides: at least one check row for every
# representative page in every browser, all of them passing, none inconclusive.
# 1.3.4 is not here: its check only compares the visible main landmark and h1 between
# portrait and landscape and looks for a lock; it does not operate content or controls.
DECISIVE_CHECKS = {
    "2.1.2": "Focus can always leave every component with Tab and Shift+Tab",
    "2.1.4": "No single-character key shortcut fires",
    "1.4.12": "No text clipped with WCAG text spacing applied",
}

# Criteria a passing Playwright check can only propose as a pass: the check reads part of what the
# criterion asks (it cannot judge exemptions, essential content or every way to operate a widget),
# so a person confirms it. The same coverage rule as DECISIVE_CHECKS, extended to scripted states:
# a passing reading for every sampled page and state in every browser, none failing or inconclusive.
PROPOSED_PASS_CHECKS = {
    "1.4.4": "No text newly clipped, overlapped or lost with the root font size doubled",
    "1.4.10": "No horizontal scrolling at 320 CSS pixels outside exempt tables, maps and scroll regions",
    "1.4.13": "Every popup that hover or focus opened stayed open, could be hovered and closed with Escape",
    "2.1.1": "Tab reached the end of each page both ways and every disclosure widget found operated with Enter",
    "2.4.3": ("No tab stop was hidden, off-screen or in positive tab order, focus never fell to the page body before the "
              "end, and Escape returned focus to each menu or dialog trigger"),
}

# Criteria decided by the standard itself.
STANDARD_PASS = {"4.1.1": "Always met for HTML and XML under the WCAG 2.1 errata (2023)"}

# Not applicable only when the full-crawl inventory proves the content is absent.
# Each entry: inventory columns that must all be zero on every crawled page.
NOT_APPLICABLE_WHEN_ABSENT = {
    "1.2.1": ["video", "audio", "media_iframe"],
    "1.2.2": ["video", "media_iframe"],
    "1.2.3": ["video", "media_iframe"],
    "1.2.4": ["video", "media_iframe"],
    "1.2.5": ["video", "media_iframe"],
    "1.4.2": ["audio", "video", "autoplay"],
    "1.3.5": ["personal_input"],
    "3.3.1": ["input"],
    "3.3.3": ["input"],
}
ABSENT_PHRASE = {
    "video": "video", "audio": "audio", "media_iframe": "embedded media player", "autoplay": "autoplaying media",
    "personal_input": "personal-data input", "input": "form input",
}

# Steps a person follows when automation cannot decide.
STEPS = {
    "1.1.1": "Review each image's alt text in context; decorative images have empty alt, informative ones an equivalent",
    "1.2.1": "For each audio-only or video-only file, confirm a transcript or equivalent",
    "1.2.2": "Play each prerecorded video; captions are present and accurate",
    "1.2.3": "For each video, confirm audio description or a full text alternative",
    "1.2.4": "For each live stream, confirm live captions",
    "1.2.5": "For each prerecorded video, confirm audio description of visual information",
    "1.3.1": "Check headings, lists, tables and form groups with a screen reader; structure matches what is seen",
    "1.3.2": "Read each template with a screen reader; reading order matches the visual order",
    "1.3.3": "Read instructions; none rely only on shape, size, location or sound",
    "1.3.4": "Rotate a phone to landscape and portrait on each template; content works in both",
    "1.3.5": "Check personal-data fields (name, email, phone, address) carry the right autocomplete values",
    "1.4.1": "Find links, states, errors and charts that use color; confirm a second cue",
    "1.4.2": "Confirm any audio that plays for more than 3 seconds can be paused or muted",
    "1.4.3": "Measure text over images and gradients the scanner could not resolve; confirm 4.5:1 (3:1 for large text)",
    "1.4.4": "Zoom text to 200% in the browser; nothing is cut off or overlaps",
    "1.4.5": "Find images that contain text; confirm the text is real text or the image is essential",
    "1.4.10": "At 320 px wide, use each template; no two-dimensional scrolling except tables, maps and diagrams",
    "1.4.11": "Measure focus rings, input borders, icons and chart parts against 3:1",
    "1.4.12": "Apply the WCAG text-spacing bookmarklet; nothing is clipped or overlaps",
    "1.4.13": "Hover and focus tooltips and menus; dismissible with Escape, hoverable, and persistent",
    "2.1.1": "Operate every menu, tab, filter, map, carousel and form with the keyboard alone",
    "2.1.2": "Tab and Shift+Tab into and out of every widget, embed and dialog",
    "2.1.4": "Press single letter and number keys on each template; nothing fires unexpectedly",
    "2.2.1": "Find time limits (sessions, rotating alerts); confirm the user can turn off, adjust or extend them",
    "2.2.2": "Find carousels, animations and auto-updating content; confirm pause, stop or hide controls",
    "2.3.1": "Look for flashing content; nothing flashes more than three times per second",
    "2.4.1": "Confirm a working skip link or landmarks let keyboard users bypass repeated blocks",
    "2.4.2": "Read each template's title; it describes the page's topic or purpose",
    "2.4.3": "Tab through each template; focus moves in a logical order and returns from dialogs",
    "2.4.4": "Read each link's text with its context; its purpose is clear",
    "2.4.5": "Confirm each page is reachable two ways (navigation, search, site map, related links)",
    "2.4.6": "Read headings and form labels; each describes its topic or purpose",
    "2.4.7": "Tab through each template; every focused element shows a visible indicator",
    "2.5.1": "Find multipoint or path gestures (maps, sliders, carousels); confirm a single-pointer alternative",
    "2.5.2": "Confirm actions fire on release, not on press, or can be aborted",
    "2.5.3": "Compare visible labels with accessible names on buttons and links; the name contains the label",
    "2.5.4": "Confirm no feature is triggered by shaking or tilting the device, or that it can be disabled",
    "3.1.1": "Confirm the page language is declared and correct",
    "3.1.2": "Find passages in other languages; confirm lang attributes",
    "3.2.1": "Focus each control; nothing changes context on focus alone",
    "3.2.2": "Change each select, radio and filter; no unexpected context change",
    "3.2.3": "Compare navigation across templates; same relative order everywhere",
    "3.2.4": "Compare repeated components (search, alerts, cards, icons); same names and labels everywhere",
    "3.3.1": "Submit each form with errors; errors are identified and described in text",
    "3.3.2": "Check every form field has a visible label or instructions",
    "3.3.3": "Confirm error messages suggest a fix where one is known",
    "3.3.4": "For legal, financial or data-changing forms, confirm review, correct or cancel before submission",
    "4.1.2": "Inspect custom widgets with a screen reader; name, role and state are announced",
    "4.1.3": "Trigger search results, filters, cart updates and errors; status changes are announced without moving focus",
}
assert set(STEPS) | set(STANDARD_PASS) == set(IDS), sorted(set(IDS) - set(STEPS) - set(STANDARD_PASS))

# Velir severity: axe critical -> Critical, serious -> High, moderate and minor -> Medium,
# best practice -> Low. Pixel-contrast text follows its margin below the threshold.
AXE_SEVERITY = {"critical": "Critical", "serious": "High", "moderate": "Medium", "minor": "Medium"}
# Browser-check and review findings carry no rating until a person confirms them.
UNRATED = "Unrated"
SEVERITY_ORDER = ["Critical", "High", "Medium", "Low", UNRATED]


def contrast_severity(ratio):
    """Pixel-contrast text: below 3:1 is High; from 3:1 up to the threshold is Medium."""
    return "High" if ratio is not None and ratio < 3 else "Medium"


# Checks whose result is only ever a lead. Missing Space on a control Enter operates satisfies
# 2.1.1 and is at most a role-expectation note under 4.1.2.
# Status-message checks (4.1.3) report what a scripted state's interaction changed: a live-region update
# is a lead toward a pass, text that appeared with no live region a lead toward a failure.
STATUS_CHECKS = {"status-message-live", "status-message-silent"}
LEAD_CHECKS = {"keyboard-button-space", "focus-order-visual-jump"} | STATUS_CHECKS

# axe rules that describe one widget's role structure. On exactly the same pages they are one
# defect (for example a tab list built from list markup), so they are one root cause.
WIDGET_STRUCTURE_RULES = {"aria-required-children", "aria-required-parent", "aria-roles", "aria-allowed-role"}

# A widget whose items sit inside elements with an invalid role (aria-roles together with a
# required-children or required-parent violation on the same pages).
CONSEQUENCE_WIDGET_WRAPPER = ("An invalid ARIA role on the elements that wrap this tab list or widget's items breaks its required "
                              "structure, so assistive technology may announce the items or the selected one inconsistently")

# Plain-language consequences for the developer list, by axe rule and browser check.
CONSEQUENCE_AXE = {
    "aria-hidden-focus": "Keyboard focus lands on controls that screen readers are told to ignore, so users hear nothing where they are",
    "aria-required-children": "This tab list or widget has an invalid ARIA structure: a role it needs inside it is missing, so assistive technology may announce its items or the selected one inconsistently",
    "aria-required-parent": "These tabs or items sit outside the ARIA parent role they need, so assistive technology may not announce them as one widget",
    "aria-roles": "An element uses an ARIA role that does not exist, so assistive technology may ignore it or announce the element inconsistently",
    "aria-allowed-attr": "An ARIA attribute this element does not support gives screen readers wrong or no information",
    "aria-valid-attr-value": "An ARIA attribute has an invalid value, so screen readers announce the wrong state or relationship",
    "aria-prohibited-attr": "An ARIA label on an element that cannot carry one is ignored by screen readers",
    "button-name": "Screen-reader users hear a button with no name and cannot tell what it does",
    "color-contrast": "Low-vision users may not be able to read this text against its background",
    "definition-list": "Screen readers misreport this definition list's structure",
    "dlitem": "Screen readers misreport this definition list's structure",
    "document-title": "The page has no title, so users cannot tell pages apart in tabs, history or a screen reader",
    "duplicate-id-aria": "Two elements share an ID used for labelling, so a screen reader may read the wrong label",
    "frame-title": "Screen-reader users reach an embedded frame with no name and cannot tell what it contains",
    "frame-title-unique": "Several frames share one name, so screen-reader users cannot tell them apart",
    "html-has-lang": "Screen readers cannot tell which language to speak the page in",
    "image-alt": "Screen-reader users miss the information this image carries",
    "input-button-name": "Screen-reader users hear a button with no name and cannot tell what it does",
    "label": "Screen-reader users reach a form field with no label and cannot tell what to enter",
    "link-in-text-block": "Links in body text look like the words around them, so people who cannot see the colour difference miss them",
    "link-name": "Screen-reader users hear a link with no name and cannot tell where it goes",
    "list": "Screen readers misreport this list, so users lose track of how many items it has",
    "listitem": "Screen readers misreport this list, so users lose track of how many items it has",
    "nested-interactive": "A control inside another control is unreachable or announced wrongly by assistive technology",
    "role-img-alt": "Screen-reader users miss the information this image carries",
    "scrollable-region-focusable": "Keyboard users cannot scroll this region to read its content",
    "select-name": "Screen-reader users reach a drop-down with no label and cannot tell what it filters",
    "svg-img-alt": "Screen-reader users miss the information this graphic carries",
    "td-headers-attr": "Screen readers cannot tell which header describes each table cell",
    "th-has-data-cells": "Screen readers cannot tell which header describes each table cell",
    "video-caption": "Deaf and hard-of-hearing users miss the speech in this video",
    "landmark-unique": "Several page regions share one name, so screen-reader users cannot tell them apart",
    "heading-order": "Heading levels skip, so screen-reader users navigating by heading can misread the page outline",
    "region": "Content sits outside any page region, so screen-reader users navigating by region can miss it",
    "page-has-heading-one": "The page has no main heading, so screen-reader users cannot jump to the start of its content",
    "landmark-one-main": "The page has no single main region for screen-reader users to jump to",
    "empty-heading": "An empty heading is announced with nothing to say",
    "tabindex": "A positive tabindex changes the keyboard order from the visual order",
    "landmark-complementary-is-top-level": "A sidebar region is nested where screen readers do not expect it",
    "landmark-no-duplicate-banner": "The page has more than one header region, which confuses region navigation",
    "landmark-no-duplicate-contentinfo": "The page has more than one footer region, which confuses region navigation",
    "image-redundant-alt": "Screen readers read the same words twice, once for the image and once for its text",
    "identical-links-same-purpose": "Links with the same name go to different places",
    "aria-dialog-name": "Screen-reader users reach a dialog with no name and cannot tell what it is for",
    "empty-table-header": "A table header with no text gives screen-reader users nothing to orient by",
    "presentation-role-conflict": "An element marked decorative is still focusable or labelled, so it is announced anyway",
    "skip-link": "The skip link points nowhere, so keyboard users cannot skip the header",
    "label-title-only": "This field is labelled only by a tooltip, which many users never see",
    "meta-viewport-large": "The page limits zoom on phones",
}
CONSEQUENCE_CHECK = {
    "keyboard-button-space": "Pressing Space on this button does nothing; keyboard users must know to use Enter",
    "keyboard-widget-activation": "Keyboard users cannot operate this control with the keys that work with a mouse click",
    "focus-pixel-difference": "Keyboard users cannot see where focus is when it reaches this element",
    "tab-focus-preserves-context": "Tabbing onto this element moves focus somewhere else, so keyboard users lose their place",
    "direct-focus-preserves-context": "Focusing this element moves focus somewhere else, so keyboard users lose their place",
    "input-change-preserves-context": "Changing this control reloads or navigates without warning",
    "expanded-state-matches-target": "Screen readers announce this section as open when it is closed, or the reverse",
    "control-name-role-state": "Screen-reader users hear this control without a name, role or state",
    "form-control-label": "This form field has no label or instruction, so users cannot tell what to enter",
    "native-tab-traversal": "Keyboard focus stops at this element and Tab cannot move past it",
    "tab-traversal-exit": "Keyboard focus stops at this element and Tab cannot move past it",
    "tab-stop-order": "Focus jumps to a hidden or out-of-order element",
    "first-stop-skip-link": "Keyboard users cannot skip the repeated header",
    "narrow-reflow": "At phone width the page scrolls sideways",
    "text-spacing-clipping": "With wider text spacing, text is cut off",
    "double-root-font-size": "At 200% text size, content is cut off or lost",
    "visible-label-in-name": "Voice-control users who say the visible label cannot activate this control",
    "printable-key-context": "A single key press triggers an action the user did not ask for",
    "phone-orientation": "The page only works in one orientation",
    "pixel-contrast": "Low-vision users may not be able to read this text against its background",
    "focus-lost-to-body": "Focus falls to the page itself partway down, so keyboard users lose their place and must start again",
    "auto-moving-content": "Content keeps moving with no way to pause it, which distracts users and hides text before they can read it",
    "flash-threshold": "Content flashes more than three times a second over a large area, which can trigger seizures",
    "self-navigation": "The page reloads or moves on by itself, so users lose their place before they finish reading",
    "form-error-text": "An invalid form submission is shown only by colour or not at all, so users cannot tell what to fix",
    "form-error-suggestion": "The error message says an entry is wrong but not how to correct it",
}
