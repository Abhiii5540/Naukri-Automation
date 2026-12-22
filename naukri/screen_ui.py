"""Handle one clearly identified Naukri chatbot question after a direct Apply.

The caller checks the current application, account, time and site limits on every
poll. A dispatched answer is never proof the job application went through.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit
from weakref import WeakKeyDictionary

from playwright.sync_api import Error, Page
from .screening import _CITIES, _city_label, resolve, restricted_choices

# Track attempts on the Python side, even if the site replaces the entire widget.
_attempts: WeakKeyDictionary = WeakKeyDictionary()
_TIMEOUT = 1200


def _job_id(page: Page, profile: dict) -> str:
    address = urlsplit(page.url)
    if address.scheme != "https" or address.netloc not in ("www.naukri.com", "naukri.com"):
        return ""
    match = re.fullmatch(r"/job-listings-[^/]+-(\d{8,16})/?", address.path)
    expected = str(profile.get("_job_id") or "")
    if match:
        return match[1] if not expected or expected == match[1] else ""
    if address.path.startswith("/myapply/") and re.fullmatch(r"\d{8,16}", expected):
        ids = [v for k, values in parse_qs(address.query).items() if k.lower() == "jobid" for v in values]
        if ids == [expected]:
            return expected
    return ""


# Take a read-only snapshot with node references so dynamic locators cannot
# silently switch to a different question between identifying and answering it.
_SNAPSHOT = r"""job => {
    const visible = e => e.getClientRects().length && getComputedStyle(e).visibility === 'visible'
        && !e.closest('[hidden],[inert],[aria-hidden=true],.visibility-hidden,[class*="visibility-hidden__"]');
    const clean = t => (t || '').replace(/\s+/g,' ').trim();
    const text = e => clean(e.innerText || e.getAttribute('aria-label'));
    const outside = e => e.closest('a,[data-href],[data-url],[formaction],[formtarget]') ||
        e.querySelector('a,[data-href],[data-url],[formaction],[formtarget]') ||
        (e.form && e.form !== e.closest('form'));
    const wrappers = [...document.querySelectorAll(
        '.chatbot_Drawer,[class*="chatbot_Drawer__"],[class*="chatbot_DrawerContentWrapper"],'+
        '[class*="chatbot_ChatbotWrapper" i],[class*="chatbot_ChatbotContainer" i],'+
        '[class*="chatbot_wrapper" i],.chatbot,.chatbot-container,.chatbot-wrapper,#chatbot,'+
        '[data-testid="chatbot"],[data-testid="screening-chatbot"]'
    )].filter(visible);
    const roots = wrappers.filter(el => !wrappers.some(p => p !== el && p.contains(el)));
    const fail = reason => ({info:{error:reason}});
    if (roots.length !== 1) return fail('No unique screening chatbot.');
    const root = roots[0];
    const all = css => [...root.querySelectorAll(css)].filter(visible);
    const leaf = list => list.filter(e => !list.some(n => n !== e && e.contains(n)));
    if (root.closest('a,.job-desc,[class*="dang-inner-html"],[class*="job-description"],[contenteditable=true]') ||
        [...document.querySelectorAll('[role=dialog],dialog[open]')].some(
            e => visible(e) && !e.contains(root) && !root.contains(e)))
        return fail('Another screen is open.');
    for (const el of [root.closest('[data-job-id]'), ...all('[data-job-id]')])
        if (el && el.dataset.jobId !== job) return fail('Screening job changed.');
    for (const form of [root.closest('form'), ...all('form')])
        if (form && (form.target || (form.hasAttribute('action') && form.action !== location.href)))
            return fail('Unverified screening form destination.');
    const checks = [...root.querySelectorAll('input[type=checkbox],[role=checkbox]')];
    const multiples = [...root.querySelectorAll('select[multiple]')];
    const multi = checks.length || multiples.length;
    if (all('iframe,[role=switch]').length ||
        all('input').some(i => !['text','number','radio','hidden','checkbox'].includes(i.type)) ||
        /\b(by submitting|i agree|i consent|i authori[sz]e)\b/i.test(root.innerText) ||
        (multi && /\b(terms|privacy|consent|agree|agreement|acknowledge|permission|authori[sz]e|i confirm|i accept|by clicking)\b/i.test(root.textContent)))
        return fail('Additional form or consent needs review.');

    // Naukri may still show the last bot turn and a footer while a new question loads.
    const drawer = root.matches('[class*="chatbot_Drawer"]');
    const transcript = all('[class*="chatbot_MessageContainer"]');
    if (drawer && (transcript.length !== 1 || all('li.loader,[class*="loader__"],[class*="_chatBotdot"]').length))
        return {info:{waiting:true}};
    const messages = leaf(all('[class*="botMsg_botMsg" i],[class*="botMsg_botText" i],'+
         '[class*="botMsg_message" i],[class*="chatbot_botMsg" i],[class*="botMessage" i],'+
         '.bot-message,.botMsg,[class*="botMsg__"],[data-testid="bot-message"]'));
    const prompts = leaf(all('.question,[data-testid=question],[class*="chatbot_question" i]'));
    if (prompts.length > 1 && !messages.length) return fail('Multiple screening questions.');
    const latest = messages.at(-1) || prompts.at(-1);
    if (!latest) return {info:{waiting:true}};
    if (drawer) {
        const turns = all('[class*="chatbot_MessageContainer"] li');
        if (!turns.length || !turns.at(-1).contains(latest) || !turns.at(-1).matches('[class*="botItem"]'))
            return {info:{waiting:true}};
    }
    const q = text(latest);
    if (!q) return {info:{waiting:true}};
    if (q.length > 320 || (q.match(/\?/g)||[]).length > 1 || latest.querySelector('a,input,textarea,select,button'))
        return fail('Complex screening question.');
    const result = {root,latest,info:{q}};
    const fields = all('input:not([type]),input[type=text],input[type=number],textarea,'+
                       '[contenteditable=true],[contenteditable=""],select');
    const radios = [...root.querySelectorAll('input[type=radio]')].map(input => {
        const label = [...input.labels].find(visible);
        return {input, control: label || input, title:label ? text(label) : clean(input.getAttribute('aria-label'))};
    }).filter(item => visible(item.control));
    const drawerSend = '[class*="sendMsgbtn_container"] .send,[class*="sendMsgbtn_container"] [class*="send__"]';
    // Naukri uses one-click chips only in the active footer. The separate
    // composer still exists behind a visibility-hidden wrapper in this mode.
    const chips = '[class*="chipsContainer"] [class*="chatbot_Chips"] [class*="chatbot_Chip"][class*="chipItem"]';
    const actions = all((drawer ? drawerSend + ',' + chips + ',' : '') + 'button,[role=button],[class*="chatbot_SendButton" i],.send-button,'+
                        '[role=radio],[class*="chatbot_Option__" i],.chatbot-option');
    const buttons = actions.filter(e => !actions.some(p => p !== e && p.contains(e)));
    const sends = buttons.filter(e => /^(send|send answer|next|submit answer|save answer|submit)$/i.test(text(e)) ||
        (!text(e) && /chatbot_SendButton|send-button/i.test(e.className)) ||
        (drawer && e.matches(drawerSend) && e.querySelector('[class*="sendMsg"]') &&
            (!/[a-z0-9]/i.test(text(e)) || /^(save|post)$/i.test(text(e)))));
    const choices = buttons.filter(e => !sends.includes(e) && text(e) &&
        !/^(close|cancel|dismiss|skip(?: (?:this )?question)?|back|edit|minimi[sz]e|expand|collapse|x|×)$/i.test(text(e)) && !e.querySelector('input'));
    if (sends.length > 1 || (sends.length && outside(sends[0])) ||
        (fields.length + Number(!!radios.length) + Number(!!choices.length)) > 1)
        return fail('Ambiguous screening controls.');
    result.send = sends[0] || null;
    if (multi) {
        // Multi-select is restricted further to two exact city prompts in Python.
        // Unsupported forms must not fall back to the generic input handler.
        const reject = () => fail('Additional form or consent needs review.');
        const unsafe = /consent|terms|privacy|agree|acknowledge|permission|subscribe|authori[sz]e/i;
        if ([...checks,...multiples].some(e => unsafe.test([e.id,e.getAttribute('name'),
                    e.getAttribute('value'),e.getAttribute('title')].join(' ')))) return reject();
        if (!result.send || /^submit$/i.test(text(result.send)) || radios.length || choices.length ||
            fields.length !== multiples.length || multiples.length > 1 || (checks.length && multiples.length) ||
            root.querySelector('a,iframe,[role=switch],input[type=radio],[role=radio]') ||
            (drawer && (checks.some(e => transcript[0].contains(e)) || transcript[0].contains(result.send))))
            return reject();
        result.info.kind = 'locations';
        if (multiples.length) {
            const field = multiples[0];
            const opts = [...field.options];
            if (!visible(field) || outside(field) || field.matches(':disabled,[aria-disabled=true]') ||
                opts.some(o => o.disabled || o.hidden || !o.value || o.closest('optgroup[disabled]')))
                return reject();
            result.field = field;
            result.options = opts;
            result.info.options = opts.map(o => clean(o.label));
            result.info.selected = opts.flatMap((o,i) => o.selected ? [i] : []);
            return result;
        }
        const names = new Set(checks.map(e => e.getAttribute('name')));
        if (names.size !== 1 || new Set(checks.map(e => e.tagName)).size !== 1) return reject();
        result.checks = checks;
        result.options = [];
        result.info.options = [];
        result.info.selected = [];
        for (const [index,box] of checks.entries()) {
            const native = box.matches('input[type=checkbox]');
            const control = native && box.labels?.length === 1 ? box.labels[0] : box;
            const label = clean(control.innerText);
            if (!root.contains(control) || !visible(control) || !label || outside(control) || outside(box) ||
                box.closest('[hidden],[inert],[aria-hidden=true],[aria-disabled=true],:disabled,.disabled') ||
                control.querySelector('button,select,textarea,[role=button]') ||
                [control,box].some(e => e.hasAttribute('aria-label') && clean(e.getAttribute('aria-label')) !== label) ||
                (native && (control === box || box.indeterminate || control.control !== box)) ||
                (!native && !['true','false'].includes(box.getAttribute('aria-checked')))) return reject();
            result.options.push(control);
            result.info.options.push(label);
            if (native ? box.checked : box.getAttribute('aria-checked') === 'true')
                result.info.selected.push(index);
        }
        return result;
    }
    if (fields.length) {
        const field = fields[0];
        if (drawer && field.isContentEditable && (!field.matches('[class*="textArea"]') ||
                !field.closest('[class*="chatbot_InputContainer"]')))
            return fail('Unrecognized screening input.');
        if (outside(field) || field.readOnly || field.disabled || field.multiple)
            return fail('Unavailable screening field.');
        result.field = field;
        if (field.tagName === 'SELECT') {
            const opts = [...field.options].filter(o => !o.disabled && !o.hidden && o.value &&
                !/^(please )?(select|choose)( an? option)?\.{0,3}$/i.test(clean(o.label)));
            result.info.options = opts.map(o => clean(o.label));
            result.info.indices = opts.map(o => o.index);
            result.info.value = opts.some(o=>o.selected) ? clean(field.selectedOptions[0].label) : '';
            result.info.kind = 'select';
        } else {
            result.info.value = clean(field.isContentEditable ? field.innerText : field.value);
            result.info.kind = 'text';
            result.info.numeric = field.type === 'number' || /^(?:decimal|numeric)$/.test(field.inputMode);
            const limit = field.getAttribute('maxlength');
            if (limit !== null && /^\d+$/.test(limit)) result.info.maxLength = Number(limit);
        }
    } else if (radios.length) {
        if (new Set(radios.map(r => r.input.name)).size !== 1 ||
            radios.some(r => !r.title || r.input.disabled || outside(r.control) || outside(r.input)))
            return fail('Unverified radio choices.');
        result.options = radios.map(r => r.control);
        result.info.options = radios.map(r => r.title);
        result.info.value = radios.find(r => r.input.checked)?.title || '';
        result.info.kind = 'radio';
    } else if (choices.length) {
        if (choices.some(e => outside(e) || e.disabled || getComputedStyle(e).pointerEvents === 'none' ||
            e.closest('[aria-disabled=true],[aria-selected=true],[aria-checked=true],[aria-pressed=true],'+
                      '.disabled,.selected,[class*="disabled__"],[class*="selected__"]')) || result.send)
            return fail('Unverified reply buttons.');
        result.options = choices;
        result.info.options = choices.map(text);
        result.info.kind = 'quick';
    } else result.info.waiting = true;
    return result;
}"""


_LOCATIONS = "which of these locations are you willing to relocate to"
_CURRENT_OR_MOVE = "please select the city you are currently residing or willing to relocate to"


def location_choices(question: str, profile: dict, options: list[str]) -> list[int]:
    """Return approved option indices or no answer. Never imply residence from willingness."""
    prompt = " ".join(question.casefold().split()).rstrip(" ?.").strip()
    if prompt not in {_LOCATIONS, _CURRENT_OR_MOVE, "preferred location"} or not 1 <= len(options) <= 60:
        return []
    if profile.get("restrict_locations") is True:
        return restricted_choices(question, profile, options)
    cities = [_city_label(label) for label in options]
    if len(set(cities)) != len(cities) or any(city not in _CITIES for city in cities):
        return []
    current = _city_label(str(profile.get("current_city") or ""))
    preferences = profile.get("work_cities", [])
    if not isinstance(preferences, list) or not all(isinstance(item, str) for item in preferences):
        return []
    if prompt == "preferred location":
        for label in preferences:
            city = _city_label(str(label))
            if city in cities:
                return [cities.index(city)]
        return []
    if prompt == _CURRENT_OR_MOVE and current in cities:
        return [cities.index(current)]
    if profile.get("relocate_india") is not True:
        return []
    if prompt == _LOCATIONS and "relocation_cities" in profile:
        approved = profile["relocation_cities"]
        if not isinstance(approved, list) or not all(isinstance(x, str) for x in approved):
            return []
        allowed = {_city_label(x) for x in approved}
        return [i for i, city in enumerate(cities) if city in allowed]
    if prompt == _LOCATIONS or (len(options) == 1 and not profile.get("preferred_move_only")):
        return list(range(len(cities)))
    # Singular prompt and no current-city option. Use an explicitly preferred
    # city only, without choosing between equally unknown alternatives.
    for label in preferences:
        city = _city_label(str(label))
        if city in cities:
            return [cities.index(city)]
    return []


def _send_locations(page, job, profile, snapshot, indices):
    """Re-read the job, prompt, controls and exact selections before every click."""
    multiple = snapshot.evaluate("s => !!s.field")
    selected = []
    for _ in range(len(indices) + 1):
        if _job_id(page, profile) != job:
            return "review"
        current = page.evaluate_handle(_SNAPSHOT, job)
        try:
            if not current.evaluate("""(n,p) => n.info.kind === 'locations' && n.latest === p.latest &&
                n.root === p.root && n.send === p.send && n.field === p.field && n.info.q === p.info.q &&
                n.options.length === p.options.length && n.options.every((e,i) =>
                    e === p.options[i] && n.info.options[i] === p.info.options[i] &&
                    (n.field || n.checks[i] === p.checks[i]))""", snapshot):
                return "review"
            if current.evaluate("s => s.info.selected") != selected:
                return "review"
            if selected == indices:
                if not current.evaluate("""s => !s.send.disabled &&
                    !s.send.closest('[aria-disabled=true],[disabled],.disabled,[class*="disabled__"]') &&
                    getComputedStyle(s.send).pointerEvents !== 'none' &&
                    (!s.field || s.field.validity.valid)"""):
                    return "review"
                current.get_property("send").as_element().click(timeout=_TIMEOUT)
                return "sent"
            if multiple:
                current.get_property("field").as_element().select_option(index=indices, timeout=_TIMEOUT)
                selected = indices
            else:
                index = indices[len(selected)]
                choice = current.evaluate_handle("(s,i) => s.options[i]", index)
                try:
                    choice.as_element().click(timeout=_TIMEOUT)
                finally:
                    choice.dispose()
                selected.append(index)
        finally:
            current.dispose()
        page.wait_for_timeout(120)
    return "review"


def _answer(page: Page, job: str, profile: dict, snapshot) -> tuple[str, str]:
    info = snapshot.evaluate("s => s.info")
    if info.get("error"):
        reason = info["error"]
        # Preserve the employer's actual question with the manual action.
        if reason in {"Ambiguous screening controls.", "Additional form or consent needs review.",
                      "Unverified reply buttons.", "Unrecognized screening input."}:
            messages = page.locator('[class*="chatbot_MessageContainer"]:visible .botMsg:visible')
            if messages.count():
                prompt = " ".join(messages.last.inner_text(timeout=1200).split())
                if 0 < len(prompt) <= 260:
                    reason += " " + prompt
        return "review", reason
    q = info.get("q", "")
    key = (job, q.casefold())
    seen = _attempts.setdefault(page, set())
    if info.get("waiting") or key in seen:
        return "waiting", q
    if info.get("kind") == "locations":
        indices = location_choices(q, profile, info["options"])
        if not indices or info["selected"]:
            return "review", q
        seen.add(key)
        return _send_locations(page, job, profile, snapshot, indices), q
    options = info.get("options")
    if info.get("value") or (options is not None and
            (not 2 <= len(options) <= 60 or len(set(options)) != len(options))):
        return "review", q
    # A singular location request can also be a dropdown or reply buttons.
    # Never reduce a multiple-location answer to an arbitrary single choice.
    cities = location_choices(q, profile, options) if options else []
    if (options and " ".join(q.casefold().split()).rstrip(" ?.").strip()
            in {_LOCATIONS, _CURRENT_OR_MOVE, "preferred location"} and len(cities) != 1):
        return "review", q
    answer = options[cities[0]] if len(cities) == 1 else resolve(
        q, profile, options, max_length=info.get("maxLength"))
    if info.get("numeric") and answer and not re.fullmatch(r"\d+(?:\.\d+)?", answer):
        return "review", q
    if not answer or (options is not None and answer not in options):
        return "review", q
    has_send = snapshot.evaluate("s => !!s.send")
    if info["kind"] == "text" and not has_send:
        return "review", q
    if _job_id(page, profile) != job or not snapshot.evaluate(
            r"s => s.latest.isConnected && s.latest.innerText.replace(/\s+/g,' ').trim() === s.info.q"):
        return "waiting", q

    # Claim the question before dispatch, even if a browser event subsequently fails.
    seen.add(key)
    if info["kind"] == "text":
        snapshot.get_property("field").as_element().fill(answer, timeout=_TIMEOUT)
    elif info["kind"] == "select":
        index = info["indices"][options.index(answer)]
        snapshot.get_property("field").as_element().select_option(index=index, timeout=_TIMEOUT)
    else:
        choice = snapshot.evaluate_handle("(s, i) => s.options[i]", options.index(answer))
        try:
            choice.as_element().click(timeout=_TIMEOUT)
        finally:
            choice.dispose()
    if not has_send:
        return "sent", q  # A quick reply or option can advance the bot immediately.

    # A change event may already have advanced to the next question. Never
    # submit that next screen, or click a stale/replaced Send button.
    # The verified Send control can take longer than a second to enable.
    # Wait only on the same prompt and input and never issue a second click.
    for _ in range(21):
        page.wait_for_timeout(120)
        if _job_id(page, profile) != job:
            return "sent", q
        current = page.evaluate_handle(_SNAPSHOT, job)
        try:
            stable = current.evaluate("""(n,p) => n.latest === p.latest && n.root === p.root &&
                n.send === p.send && n.field === p.field && n.info.q === p.info.q &&
                n.info.kind === p.info.kind""", snapshot)
            if not stable:
                return "waiting", q
            enabled = current.evaluate("""s => !s.send.disabled &&
                !s.send.closest('[aria-disabled=true],[disabled],.disabled,[class*="disabled__"]') &&
                getComputedStyle(s.send).pointerEvents !== 'none'""")
            if not enabled:
                continue
            valid = current.evaluate("""(s,a) => s.info.value === a &&
                (!s.field || typeof s.field.validity === 'undefined' || s.field.validity.valid)""", answer)
            if not valid:
                return "review", q
            current.get_property("send").as_element().click(timeout=_TIMEOUT)
            return "sent", q
        finally:
            current.dispose()
    return "review", q


def advance(page: Page, profile: dict) -> tuple[str, str]:
    """Attempt one matching answer. Never click Apply, dismiss, agree or retry."""
    try:
        job = _job_id(page, profile)
        if not job:
            return "review", "Unverified job or screening page."
        snap = page.evaluate_handle(_SNAPSHOT, job)
        try:
            return _answer(page, job, profile, snap)
        finally:
            snap.dispose()
    except Error:
        return "review", "Screening screen changed. Check application status."
