// The server renders every example row. Filtering is optional and confined to this illustration.
function setupExample() {
    const list = document.querySelector("#payment-list");
    if (!list) return;

    const search = document.querySelector(".quick-search input");
    const category = document.querySelector("#category-filter");
    const toggle = document.querySelector(".expand-list");
    const empty = document.querySelector(".no-matches");
    const rows = Array.from(list.children);
    const limit = 4;
    let expanded = false;

    function update() {
        const query = search.value.trim().toLocaleLowerCase();
        let count = 0;
        for (const row of rows) {
            const matches = (!category.value || category.value === row.dataset.category)
                && row.querySelector(".service-name strong").textContent.toLocaleLowerCase().includes(query);
            if (matches) count++;
            row.hidden = !matches || (!query && !expanded && count > limit);
        }
        empty.hidden = count > 0;
        toggle.hidden = Boolean(query) || count <= limit;
        toggle.setAttribute("aria-expanded", String(expanded));
    }
    search.closest("label").hidden = false;
    category.closest(".filter").hidden = false;
    toggle.addEventListener("click", () => {
        expanded = !expanded;
        update();
    });
    category.addEventListener("change", () => {
        expanded = false;
        update();
    });
    search.addEventListener("input", update);
    search.addEventListener("keydown", event => {
        if (event.key === "Enter") document.getElementById("subscriptions").focus();
    });
    const currentPage = document.querySelector("nav [aria-current=page]");
    const sections = Array.from(document.querySelectorAll('nav a[href^="#"]'));
    function updateNavigation() {
        const target = sections.find(link => link.hash === location.hash);
        for (const link of sections) link.removeAttribute("aria-current");
        if (target) {
            currentPage.removeAttribute("aria-current");
            target.setAttribute("aria-current", "location");
        } else {
            currentPage.setAttribute("aria-current", "page");
        }
    }
    window.addEventListener("hashchange", updateNavigation);
    updateNavigation();
    document.addEventListener("keydown", event => {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
            event.preventDefault();
            search.focus();
            search.select();
        }
    });
    update();
}

// Keep the real select for Django, no-script navigation, form reset and submission.
function enhanceSelect(select) {
    if (select.multiple || select.size > 1 || select.disabled || !select.id
        || select.querySelector("optgroup, option:disabled")) return;

    const labels = Array.from(select.labels);
    const name = labels.map(label => label.textContent.trim().replace(/:$/, "")).join(" ");
    if (!name) return;
    const combo = document.createElement("div");
    combo.className = "combo";
    const trigger = document.createElement("button");
    trigger.className = "combo-trigger";
    trigger.type = "button";
    trigger.id = select.id + "-trigger";
    trigger.setAttribute("role", "combobox");
    trigger.setAttribute("aria-haspopup", "listbox");
    trigger.setAttribute("aria-expanded", "false");
    for (const attr of ["aria-invalid", "aria-describedby"]) {
        if (select.hasAttribute(attr)) trigger.setAttribute(attr, select.getAttribute(attr));
    }
    if (select.required) trigger.setAttribute("aria-required", "true");
    const popup = document.createElement("div");
    popup.className = "combo-popup";
    popup.hidden = true;
    const list = document.createElement("ul");
    list.className = "combo-list";
    list.id = select.id + "-list";
    list.setAttribute("role", "listbox");
    list.setAttribute("aria-label", name);
    trigger.setAttribute("aria-controls", list.id);
    const search = document.createElement("input");
    search.type = "search";
    search.autocomplete = "off";
    search.placeholder = document.body.dataset.search;
    search.setAttribute("aria-label", search.placeholder + " · " + name);
    search.setAttribute("role", "combobox");
    search.setAttribute("aria-autocomplete", "list");
    search.setAttribute("aria-controls", list.id);
    search.setAttribute("aria-expanded", "true");
    const searchable = select.options.length > 12;
    if (searchable) popup.append(search);
    const empty = document.createElement("p");
    empty.setAttribute("role", "status");
    empty.textContent = document.body.dataset.noResults;
    empty.hidden = true;
    popup.append(list, empty);
    combo.append(trigger, popup);

    // Keep focus on the combobox until the option's click has committed the choice.
    list.addEventListener("mousedown", event => {
        if (event.target.closest("[role=option]")) event.preventDefault();
    });
    const options = Array.from(select.options, (option, index) => {
        const row = document.createElement("li");
        row.textContent = option.label;
        row.setAttribute("role", "option");
        row.id = select.id + "-option-" + index;
        row.addEventListener("click", () => choose(index));
        list.append(row);
        return row;
    });
    let active;
    let visible = options;
    let prefix = "";
    let lastKey = 0;
    const focusTarget = searchable ? search : trigger;

    function sync() {
        trigger.textContent = select.selectedOptions[0]?.label || "";
        trigger.setAttribute("aria-label", name + ": " + trigger.textContent);
        options.forEach((row, i) => row.setAttribute("aria-selected", String(i === select.selectedIndex)));
    }

    function highlight(row) {
        active?.classList.remove("highlight");
        active = row;
        if (!row) {
            focusTarget.removeAttribute("aria-activedescendant");
            return;
        }
        active.classList.add("highlight");
        focusTarget.setAttribute("aria-activedescendant", row.id);
        // Rows with long names can wrap to different heights.
        list.scrollTop = row.offsetTop - list.offsetTop - (list.clientHeight - row.offsetHeight) / 2;
    }

    function filter() {
        const term = search.value.trim().toLocaleLowerCase().replaceAll(" ", "_");
        visible = options.filter(row => {
            row.hidden = !row.textContent.toLocaleLowerCase().includes(term);
            return !row.hidden;
        });
        empty.hidden = visible.length > 0;
        const current = options[select.selectedIndex];
        highlight(visible.includes(current) ? current : visible[0]);
    }

    function open() {
        const rect = trigger.getBoundingClientRect();
        popup.classList.toggle("above", innerHeight - rect.bottom < 305 && rect.top > innerHeight - rect.bottom);
        trigger.setAttribute("aria-expanded", "true");
        popup.hidden = false;
        search.value = "";
        prefix = "";
        focusTarget.focus({preventScroll: true});
        filter();
    }

    function close(returnFocus) {
        popup.hidden = true;
        trigger.setAttribute("aria-expanded", "false");
        focusTarget.removeAttribute("aria-activedescendant");
        if (returnFocus) trigger.focus({preventScroll: true});
    }

    function choose(index) {
        const changed = index !== select.selectedIndex;
        select.selectedIndex = index;
        close(true);
        if (changed) {
            select.dispatchEvent(new Event("input", {bubbles: true}));
            select.dispatchEvent(new Event("change", {bubbles: true}));
        }
    }

    trigger.addEventListener("click", () => popup.hidden ? open() : close(true));
    search.addEventListener("input", filter);
    combo.addEventListener("keydown", event => {
        const {key} = event;
        if (key === "Tab") {
            if (!popup.hidden) close(true);
            return;
        }
        if (key === "Escape" && !popup.hidden) {
            event.preventDefault();
            close(true);
            return;
        }
        if (key === "Enter" || (key === " " && event.target === trigger)) {
            event.preventDefault();
            if (popup.hidden) open();
            else if (active) choose(options.indexOf(active));
            return;
        }
        if (key === "ArrowDown" || key === "ArrowUp" || key === "Home" || key === "End") {
            if (event.target === search && ["Home", "End"].includes(key)) return;
            event.preventDefault();
            if (popup.hidden) open();
            const step = key === "ArrowDown" ? 1 : -1;
            const next = Math.max(0, Math.min(visible.length - 1, visible.indexOf(active) + step));
            highlight(key === "Home" ? visible[0] : key === "End" ? visible.at(-1) : visible[next]);
        } else if (event.target === trigger && key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
            event.preventDefault();
            if (popup.hidden) open();
            if (searchable) {
                search.value = key;
                filter();
            } else {
                const now = performance.now();
                prefix = (now - lastKey < 600 ? prefix : "") + key.toLocaleLowerCase();
                lastKey = now;
                const match = visible.find(row => row.textContent.toLocaleLowerCase().startsWith(prefix));
                if (match) highlight(match);
            }
        }
    });
    document.addEventListener("pointerdown", event => {
        if (!popup.hidden && !combo.contains(event.target)) close(false);
    });
    combo.addEventListener("focusout", event => {
        if (event.relatedTarget && !combo.contains(event.relatedTarget)) close(false);
    });
    select.addEventListener("change", sync);
    select.form?.addEventListener("reset", () => requestAnimationFrame(sync));
    window.addEventListener("pageshow", sync);
    sync();
    select.after(combo);
    select.hidden = true;
    labels.forEach(label => { label.htmlFor = trigger.id; });
}

setupExample();
document.querySelectorAll("select").forEach(enhanceSelect);

// Start correction at the first visible invalid control, including enhanced selects.
const invalid = document.querySelector("main [aria-invalid=true]:not([hidden]), main .errorlist.nonfield");
if (invalid) {
    if (invalid.matches(".errorlist")) invalid.tabIndex = -1;
    invalid.focus();
}

// Keep the selected file in the browser while the server validates the headers.
document.addEventListener("submit", async event => {
    const statementForm = event.target;
    if (!statementForm.matches("[data-csv-headers]")) return;
    event.preventDefault();
    const button = statementForm.querySelector("button[type=submit]");
    if (button.disabled) return;
    button.disabled = true;
    statementForm.querySelector("[data-csv-status]").textContent = statementForm.dataset.csvHeaders;
    try {
        const response = await fetch(statementForm.action, {
            method: "POST", body: new FormData(statementForm),
        });
        const page = new DOMParser().parseFromString(await response.text(), "text/html");
        const next = page.querySelector("#csv-upload");
        if (!next) {
            const main = document.querySelector("main");
            main.replaceChildren(...page.querySelector("main").childNodes);
            main.focus();
            return;
        }
        if (next.querySelector("[name=token]")) {
            next.querySelector("[name=statement]").replaceWith(statementForm.elements.statement);
            next.querySelector("[data-reselect]").hidden = true;
        }
        statementForm.closest("#csv-upload").replaceWith(next);
        next.querySelectorAll("select").forEach(enhanceSelect);
        const error = next.querySelector(".errorlist");
        if (error) error.tabIndex = -1;
        (error || next.querySelector("h2")).focus();
    } catch {
        button.disabled = false;
        if (statementForm.isConnected) statementForm.submit();
    }
});
