const byId = id => document.getElementById(id);
let labels, masks;
let data;
let split = "development";
let visible = [];
let original;
let draft;
let selection;
let saving = false;

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function dirty() {
  return draft && (!original || JSON.stringify(draft.entities) !== JSON.stringify(original.entities));
}

function canLeave() {
  return !saving && (!dirty() || confirm("Discard unsaved changes to this message?"));
}

function renderList() {
  const query = byId("search").value.toLowerCase().trim();
  visible = data[split].filter(row =>
    [row.id, row.text, ...row.languages, row.template_id].some(part => part.toLowerCase().includes(query))
  );
  byId("count").textContent = visible.length + " of " + data[split].length + " messages";
  const list = byId("records");
  list.replaceChildren();
  for (const row of visible) {
    const item = element("button", "");
    item.append(element("b", row.id), element("small", row.languages.join(" · ")), element("span", row.text));
    item.setAttribute("aria-current", row.id === draft?.id ? "true" : "false");
    item.onclick = () => {
      if (canLeave()) openRecord(row);
    };
    list.append(item);
  }
  if (!visible.length) list.append(element("p", "No matching messages."));
  const index = visible.indexOf(original);
  byId("position").textContent = index < 0 ? "" : (index + 1) + " / " + visible.length;
  byId("prev").disabled = index <= 0;
  byId("next").disabled = index < 0 || index === visible.length - 1;
}

function openRecord(record, isNew = false) {
  original = isNew ? null : record;
  draft = structuredClone(record);
  const readonly = split === "evaluation";
  byId("notice").textContent = readonly ? "Evaluation is read-only. Keep these messages out of rule tuning." : "";
  byId("editor").hidden = !draft;
  byId("title").textContent = draft?.id ?? "No messages";
  byId("languages").textContent = draft?.languages.join(" · ") ?? "";
  for (const id of ["tools", "clear", "reset", "save"]) byId(id).hidden = readonly;
  for (const id of Object.keys(data)) byId(id).setAttribute("aria-pressed", id === split);
  byId("new").disabled = readonly;
  renderList();
  byId("records").querySelector('[aria-current="true"]')?.scrollIntoView({block: "nearest"});
  if (draft) renderAnnotations();
}

function annotationRow(entity, value) {
  const row = element("div", "", "entity");
  const select = document.createElement("select");
  select.setAttribute("aria-label", "Label for " + value);
  for (const label of labels) select.add(new Option(label, label));
  select.value = entity.type;
  select.className = entity.type;
  select.disabled = split === "evaluation";
  select.onchange = () => {
    entity.type = select.value;
    renderAnnotations();
  };
  row.append(select, element("strong", value), element("code", "[" + entity.start + ", " + entity.end + ")"),
    element("small", masks[entity.type] ? "Mask" : "Keep"));
  if (split === "development") {
    const remove = element("button", "×");
    remove.setAttribute("aria-label", "Remove label from " + value);
    remove.onclick = () => {
      draft.entities = draft.entities.filter(item => item !== entity);
      renderAnnotations();
    };
    row.append(remove);
  }
  return row;
}

function renderAnnotations() {
  const message = byId("message");
  const rows = byId("rows");
  const preview = byId("preview");
  for (const node of [message, rows, preview]) node.replaceChildren();

  // Array.from indexes Unicode code points, matching Python even after emoji.
  const chars = Array.from(draft.text);
  let cursor = 0;
  for (const entity of draft.entities) {
    const prefix = chars.slice(cursor, entity.start).join("");
    const value = chars.slice(entity.start, entity.end).join("");
    message.append(prefix, element("mark", value, entity.type));
    preview.append(prefix, masks[entity.type] ? element("mark", masks[entity.type], entity.type) : value);
    rows.append(annotationRow(entity, value));
    cursor = entity.end;
  }
  const tail = chars.slice(cursor).join("");
  message.append(tail);
  preview.append(tail);
  draft.expected_redacted_text = preview.textContent;
  byId("total").textContent = draft.entities.length;
  byId("clear").disabled = !draft.entities.length;
  if (!draft.entities.length) rows.append(element("p", "No labeled identifiers."));
  byId("state").textContent = dirty() ? "Unsaved changes" : draft.template_id;
  byId("reset").textContent = original ? "Reset" : "Discard draft";
  byId("reset").disabled = !dirty();
  byId("save").disabled = !dirty();
  setSelection(null);
}

function setSelection(span, hint) {
  selection = span;
  byId("help").textContent = hint || "Select text above, then choose a label.";
  for (const button of byId("tools").querySelectorAll("button")) button.disabled = !span;
}

document.addEventListener("selectionchange", () => {
  if (!draft || split !== "development") return;
  const selected = window.getSelection();
  const message = byId("message");
  if (!selected.rangeCount || selected.isCollapsed) return;
  const range = selected.getRangeAt(0);
  if (!message.contains(range.commonAncestorContainer)) return setSelection(null);
  const prefix = document.createRange();
  prefix.selectNodeContents(message);
  prefix.setEnd(range.startContainer, range.startOffset);
  const raw = range.toString();
  const value = raw.trim();
  if (!value) return setSelection(null);
  const start = Array.from(prefix.toString() + raw.slice(0, raw.indexOf(value))).length;
  const end = start + Array.from(value).length;
  if (draft.entities.some(item => item.start < end && item.end > start)) {
    return setSelection(null, "Already labeled. Change its label below or remove it to adjust the range.");
  }
  setSelection({start, end}, "Selected “" + value + "” · [" + start + ", " + end + ")");
});

function buildChoices(config) {
  labels = config.labels;
  masks = config.masks;
  byId("manual").closest("details").hidden = config.manual.length === 0;
  for (const type of labels) {
    const manual = config.manual.includes(type);
    const button = element("button", type, type);
    button.title = manual ? "Manual annotation only" : "Detector or context rule available";
    button.onclick = () => {
      if (!selection) return;
      draft.entities.push({type, ...selection});
      draft.entities.sort((a, b) => a.start - b.start);
      renderAnnotations();
    };
    byId(manual ? "manual" : "choices").append(button);
  }
}

byId("clear").onclick = () => {
  draft.entities = [];
  renderAnnotations();
};
byId("reset").onclick = () => openRecord(original ?? data.development[0]);
byId("search").oninput = () => { if (data) renderList(); };
for (const [id, delta] of [["prev", -1], ["next", 1]]) {
  byId(id).onclick = () => {
    if (canLeave()) openRecord(visible[visible.indexOf(original) + delta]);
  };
}
for (const name of ["development", "evaluation"]) {
  byId(name).onclick = () => {
    if (!data || split === name || !canLeave()) return;
    split = name;
    byId("search").value = "";
    openRecord(data[split][0]);
  };
}

byId("new").onclick = () => {
  byId("formError").textContent = "";
  byId("dialog").showModal();
};
byId("cancel").onclick = () => byId("dialog").close();
byId("form").onsubmit = event => {
  event.preventDefault();
  const form = new FormData(event.target);
  const text = form.get("text");
  const languages = form.get("languages").split(",").map(s => s.trim());
  const template_id = form.get("template");
  if (!text.trim() || new Set(languages).size !== languages.length ||
      languages.some(tag => !/^[a-z]{2,3}-[A-Z][a-z]{3}$/.test(tag))) {
    byId("formError").textContent = "Enter a message and unique language tags like mr-Deva, en-Latn.";
    return;
  }
  const records = [...data.development, ...data.evaluation];
  if (records.some(row => row.text === text) || data.evaluation.some(row => row.template_id === template_id)) {
    byId("formError").textContent = "Duplicate message or reserved evaluation template. Try a new example.";
    return;
  }
  if (!canLeave()) return;
  const next = Math.max(0, ...records.map(row => Number(row.id.slice(4)))) + 1;
  const id = "MSG_" + String(next).padStart(3, "0");
  byId("dialog").close();
  event.target.reset();
  byId("search").value = "";
  openRecord({id, template_id, languages, text, entities: [], expected_redacted_text: text}, true);
};

byId("save").onclick = async () => {
  saving = true;
  byId("workspace").inert = true;
  byId("state").textContent = "Saving…";
  try {
    const response = await fetch("/development", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({original, record: draft})
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    if (original) data.development[data.development.indexOf(original)] = draft;
    else data.development.push(draft);
    openRecord(draft);
    byId("state").textContent = "Saved to development.jsonl";
  } catch (error) {
    byId("state").textContent = "Unsaved changes";
    byId("notice").textContent = error.message;
  } finally {
    saving = false;
    byId("workspace").inert = false;
  }
};
window.onbeforeunload = event => {
  if (dirty()) {
    event.preventDefault();
    event.returnValue = true;
  }
};

async function start() {
  try {
    const config = await fetch("/entities");
    if (!config.ok) throw new Error("Unable to load the entity registry.");
    buildChoices(await config.json());
    const response = await fetch("/records");
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    data = result;
    openRecord(data.development[0]);
  } catch (error) {
    byId("title").textContent = "Cannot load messages";
    byId("notice").textContent = error.message;
  }
}
start();
