import {readSummary} from "./stream.mjs";

const byId = id => document.getElementById(id);
const selector = byId("documents");
const detailed = byId("detailed");
const button = byId("generate");
const output = byId("output");
const copy = byId("copy");
let controller;
let short = false;

function status(label, style = "") {
  byId("status").className = style;
  byId("status").textContent = label;
}

function reset(message = "Ready to summarize", hint = "Generate a summary to see it appear here in real time.") {
  output.hidden = copy.hidden = true;
  output.textContent = "";
  byId("empty").hidden = false;
  byId("message").textContent = message;
  byId("hint").textContent = hint;
  byId("first").textContent = byId("total").textContent = "—";
  status("Waiting");
}

async function loadDocument() {
  selector.disabled = detailed.disabled = button.disabled = true;
  reset();
  byId("short").hidden = true;
  byId("title").textContent = "Loading…";
  byId("source").textContent = byId("source-count").textContent = "";
  try {
    const response = await fetch("/documents/" + selector.value);
    if (!response.ok) throw new Error();
    const {title, content} = await response.json();
    byId("title").textContent = title;
    byId("source").textContent = content;
    byId("source").parentElement.scrollTop = 0;
    const words = content.trim().split(/\s+/).length;
    byId("source-count").textContent = words.toLocaleString("en") + (words === 1 ? " word" : " words");
    short = words <= 150;
    byId("short").hidden = !short;
    if (short) detailed.checked = false;
    detailed.disabled = short;
    button.disabled = false;
  } catch {
    byId("title").textContent = "Document unavailable";
    reset("Unable to load document", "Select another document or reload this page.");
    status("Unavailable", "error");
  } finally {
    selector.disabled = false;
  }
}

async function loadOptions() {
  try {
    const options = [];
    for (let offset = 0; ; offset += 100) {
      const response = await fetch("/documents?offset=" + offset);
      if (!response.ok) throw new Error();
      const page = await response.json();
      for (const {id, title} of page) options.push(new Option(title, id));
      if (page.length < 100) break;
    }
    if (!options.length) {
      selector.replaceChildren(new Option("No documents"));
      reset("No documents yet", "Add a document through the API, then reload this page.");
      return;
    }
    selector.replaceChildren(...options);
    await loadDocument();
  } catch {
    selector.replaceChildren(new Option("Documents unavailable"));
    reset("Unable to load documents", "Check your connection and reload this page.");
    status("Unavailable", "error");
  }
}

async function generate() {
  if (controller) {
    controller.abort();
    return;
  }
  controller = new AbortController();
  const {signal} = controller;
  reset("Generating summary…", "Waiting for the first text from the model.");
  status("Generating", "active");
  selector.disabled = detailed.disabled = true;
  button.classList.add("running");
  button.querySelector("span").textContent = "Stop generation";
  const start = performance.now();
  const elapsed = () => ((performance.now() - start) / 1000).toFixed(2) + " s";
  const timer = setInterval(() => byId("total").textContent = elapsed(), 100);
  let code;
  try {
    const response = await fetch("/documents/" + selector.value + "/summary?detailed=" + detailed.checked, {
      method: "POST", headers: {Accept: "text/event-stream"}, signal
    });
    code = response.status;
    if (!response.ok || !response.headers.get("content-type")?.startsWith("text/event-stream")) {
      throw new Error();
    }
    let text = "";
    await readSummary(response.body, delta => {
      text += delta;
      if (output.hidden && text.trim()) {
        byId("first").textContent = elapsed();
        byId("empty").hidden = true;
        output.hidden = false;
        output.classList.add("streaming");
        output.scrollTop = 0;
        status("Streaming", "active");
      }
      const following = output.scrollTop + output.clientHeight >= output.scrollHeight - 8;
      output.textContent = text;
      if (following) output.scrollTop = output.scrollHeight;
    });
    signal.throwIfAborted();
    byId("total").textContent = elapsed();
    status("Complete", "active");
    copy.hidden = false;
  } catch {
    if (signal.aborted) {
      reset("Generation stopped", "Partial text was discarded. You can start again.");
      status("Stopped");
    } else {
      const hint = code === 503 ? "Document summaries are not configured on this server."
        : code === 404 ? "Document no longer available. Reload this page."
        : "The stream did not complete. Please try again.";
      reset("Summary unavailable", hint);
      status("Error", "error");
    }
  } finally {
    clearInterval(timer);
    controller = null;
    output.classList.remove("streaming");
    button.classList.remove("running");
    button.querySelector("span").textContent = "Generate summary";
    selector.disabled = false;
    detailed.disabled = short;
  }
}

copy.onclick = async () => {
  try {
    await navigator.clipboard.writeText(output.textContent);
    status("Copied", "active");
  } catch {
    status("Copy failed", "error");
  }
};
selector.onchange = loadDocument;
detailed.onchange = () => reset();
button.onclick = generate;
loadOptions();
