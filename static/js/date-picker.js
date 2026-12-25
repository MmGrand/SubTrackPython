// Django renders a native date control until the local calendar is ready.
const picker = document.getElementById("date-picker");
if (picker && typeof picker.showModal === "function") setupDatePicker(picker);

function setupDatePicker(dialog) {
    const russian = document.documentElement.lang === "ru";
    const locale = russian ? "ru-RU" : "en-US";
    const monthName = new Intl.DateTimeFormat(locale, {month: "long", year: "numeric", timeZone: "UTC"});
    const weekday = new Intl.DateTimeFormat(locale, {weekday: "short", timeZone: "UTC"});
    const fullDate = new Intl.DateTimeFormat(locale, {dateStyle: "full", timeZone: "UTC"});
    const grid = dialog.querySelector("tbody");
    const today = parseDate(dialog.dataset.today);
    const previous = dialog.querySelector(".date-prev");
    const next = dialog.querySelector(".date-next");
    let field;
    let cursor;
    let selected;

    // Calendar arithmetic uses UTC components only. Today comes from the owner's profile.
    function parseDate(value) {
        const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
        const local = (russian ? /^(\d{1,2})\.(\d{1,2})\.(\d{4})$/ : /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/).exec(value);
        if (!iso && !local) return null;
        const year = Number(iso ? iso[1] : local[3]);
        const month = Number(iso ? iso[2] : local[russian ? 2 : 1]);
        const day = Number(iso ? iso[3] : local[russian ? 1 : 2]);
        const date = new Date(0);
        date.setUTCFullYear(year, month - 1, day);
        return year && date.getUTCFullYear() === year && date.getUTCMonth() === month - 1
            && date.getUTCDate() === day ? date : null;
    }

    function display(date) {
        const [year, month, day] = date.toISOString().slice(0, 10).split("-");
        return russian ? day + "." + month + "." + year : month + "/" + day + "/" + year;
    }

    function maskDate(input) {
        const separator = russian ? "." : "/";
        input.inputMode = "numeric";
        input.placeholder = russian ? "ДД.ММ.ГГГГ" : "MM/DD/YYYY";

        // Backspace and Delete next to a separator should still remove a digit.
        input.addEventListener("beforeinput", event => {
            const pos = input.selectionStart;
            if (event.isComposing || pos !== input.selectionEnd) return;
            if (event.inputType === "deleteContentBackward" && input.value[pos - 1] === separator) {
                input.setSelectionRange(pos - 2, pos === input.value.length ? pos : pos - 1);
            } else if (event.inputType === "deleteContentForward" && input.value[pos] === separator) {
                input.setSelectionRange(pos + 1, pos + 2);
            }
        });

        input.addEventListener("input", event => {
            if (event.isComposing) return;
            const raw = input.value;
            if (event.inputType === "insertFromPaste" || event.data?.length > 1) {
                const date = parseDate(raw.trim());
                if (date) {
                    input.value = display(date);
                    return;
                }
            }

            const parts = raw.split(separator);
            if (event.data === separator && input.selectionStart === raw.length && parts.length <= 3) {
                // Accept explicit separators too, including a single digit like "5.".
                const index = parts.length - 2;
                if (/^\d$/.test(parts[index])) {
                    parts[index] = "0" + parts[index];
                    input.value = parts.join(separator);
                    return;
                }
            }
            // Editing an existing day or month must not pull digits from the year.
            if (parts.length === 3 && parts[2] && /^\d{0,2}$/.test(parts[0])
                && /^\d{0,2}$/.test(parts[1]) && /^\d{1,4}$/.test(parts[2])) return;

            const digits = raw.replace(/\D/g, "").slice(0, 8);
            const before = raw.slice(0, input.selectionStart).replace(/\D/g, "").length;
            const first = digits.slice(0, 2);
            const second = digits.slice(2, 4);
            const year = digits.slice(4);
            let formatted = first;
            if (first.length === 2) formatted += separator + second;
            if (second.length === 2) formatted += separator + year;
            if (formatted === raw) return;
            let caret = Math.min(before, 8);
            if (before >= 2) caret++;
            if (before >= 4) caret++;
            input.value = formatted;
            input.setSelectionRange(caret, caret);
        });
    }

    function weekIndex(date) {
        return (date.getUTCDay() + (russian ? 6 : 0)) % 7;
    }

    const week = dialog.querySelector("thead tr");
    for (let i = 0; i < 7; i++) {
        const th = document.createElement("th");
        th.scope = "col";
        th.textContent = weekday.format(Date.UTC(2024, 0, (russian ? 1 : 7) + i));
        week.append(th);
    }

    function renderMonth() {
        dialog.querySelector("#date-month").textContent = monthName.format(cursor);
        const first = new Date(cursor);
        first.setUTCDate(1);
        const month = first.getUTCMonth();
        const offset = weekIndex(first);
        previous.disabled = first.getUTCFullYear() === 1 && month === 0;
        next.disabled = first.getUTCFullYear() === 9999 && month === 11;
        grid.replaceChildren();
        const date = new Date(first);
        for (let i = 0; i < 42; i++) {
            if (i % 7 === 0) grid.insertRow();
            const cell = grid.rows[grid.rows.length - 1].insertCell();
            date.setTime(first.getTime());
            date.setUTCDate(i - offset + 1);
            if (date.getUTCFullYear() < 1 || date.getUTCFullYear() > 9999) continue;

            const day = document.createElement("button");
            day.type = "button";
            day.textContent = date.getUTCDate();
            day.dataset.date = date.toISOString().slice(0, 10);
            day.setAttribute("aria-label", fullDate.format(date));
            day.tabIndex = date.getTime() === cursor.getTime() ? 0 : -1;
            if (date.getUTCMonth() !== month) day.className = "outside";
            if (+date === +today) day.setAttribute("aria-current", "date");
            cell.setAttribute("aria-selected", String(selected !== null && +date === +selected));
            cell.append(day);
        }
    }

    function moveMonth(step) {
        const date = new Date(cursor);
        date.setUTCMonth(date.getUTCMonth() + step, 1);
        if (date.getUTCFullYear() < 1 || date.getUTCFullYear() > 9999) return;
        const end = new Date(date);
        end.setUTCMonth(end.getUTCMonth() + 1, 0);
        date.setUTCDate(Math.min(cursor.getUTCDate(), end.getUTCDate()));
        cursor = date;
        renderMonth();
    }

    function choose(date) {
        field.value = date ? display(date) : "";
        dialog.close();
        field.dispatchEvent(new Event("input", {bubbles: true}));
        field.dispatchEvent(new Event("change", {bubbles: true}));
    }

    function focusDay() {
        grid.querySelector('[tabindex="0"]').focus({preventScroll: true});
    }

    dialog.querySelector(".date-close").addEventListener("click", () => dialog.close());
    dialog.querySelector(".date-clear").addEventListener("click", () => choose(null));
    dialog.querySelector(".date-today").addEventListener("click", () => choose(today));
    previous.addEventListener("click", () => moveMonth(-1));
    next.addEventListener("click", () => moveMonth(1));
    grid.addEventListener("click", event => {
        const day = event.target.closest("button[data-date]");
        if (day) choose(parseDate(day.dataset.date));
    });
    grid.addEventListener("keydown", event => {
        const weekday = weekIndex(cursor);
        const steps = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7, Home: -weekday, End: 6 - weekday};
        if (Object.hasOwn(steps, event.key)) {
            const date = new Date(cursor);
            date.setUTCDate(date.getUTCDate() + steps[event.key]);
            if (date.getUTCFullYear() < 1 || date.getUTCFullYear() > 9999) return;
            cursor = date;
            renderMonth();
        } else if (event.key === "PageUp" || event.key === "PageDown") {
            moveMonth((event.key === "PageUp" ? -1 : 1) * (event.shiftKey ? 12 : 1));
        } else return;
        event.preventDefault();
        focusDay();
    });
    dialog.addEventListener("click", event => {
        if (event.target !== dialog) return;
        const bounds = dialog.getBoundingClientRect();
        if (event.clientX < bounds.left || event.clientX > bounds.right
            || event.clientY < bounds.top || event.clientY > bounds.bottom) dialog.close();
    });

    for (const input of document.querySelectorAll('input[type="date"]:enabled')) {
        const toggle = document.getElementById("date-toggle").content.firstElementChild.cloneNode(true);
        const label = input.labels[0].textContent.trim().replace(/:$/, "");
        toggle.setAttribute("aria-label", toggle.textContent.trim() + " · " + label);
        const wrapper = document.createElement("div");
        wrapper.className = "date-field";
        input.before(wrapper);
        wrapper.append(input, toggle);
        // Keep the original label, form name, linked errors and invalid user input.
        const initial = parseDate(input.value);
        const raw = input.getAttribute("value") || "";
        input.type = "text";
        maskDate(input);
        input.autocomplete = "off";
        input.value = initial ? display(initial) : raw;
        input.addEventListener("blur", () => {
            const date = parseDate(input.value);
            if (date) input.value = display(date);
        });
        toggle.addEventListener("click", () => {
            field = input;
            selected = parseDate(field.value);
            cursor = selected || today;
            dialog.querySelector("#date-label").textContent = label;
            renderMonth();
            toggle.focus({preventScroll: true});
            dialog.showModal();
            focusDay();
        });
        input.addEventListener("keydown", event => {
            if (event.altKey && event.key === "ArrowDown") {
                event.preventDefault();
                toggle.click();
            }
        });
    }
}
