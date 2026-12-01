const form = document.getElementById("ask-form");
const questionBox = document.getElementById("question");
const askButton = document.getElementById("ask-button");
const statusBox = document.getElementById("status");
const resultBox = document.getElementById("result");

document.querySelectorAll(".chip").forEach(function (chip) {
  chip.addEventListener("click", function () {
    questionBox.value = chip.textContent.trim();
    form.requestSubmit();
  });
});

form.addEventListener("submit", function (event) {
  event.preventDefault();
  const question = questionBox.value.trim();
  if (!question) {
    return;
  }
  runQuestion(question);
});

function runQuestion(question) {
  askButton.disabled = true;
  resultBox.hidden = true;
  statusBox.hidden = false;
  statusBox.textContent = "Reading the schema, choosing datasets, writing SQL...";

  fetch("/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question: question })
  })
    .then(function (response) { return response.json(); })
    .then(function (data) {
      statusBox.hidden = true;
      askButton.disabled = false;
      if (data.error) {
        statusBox.hidden = false;
        statusBox.textContent = data.error;
        return;
      }
      render(data);
    })
    .catch(function () {
      askButton.disabled = false;
      statusBox.hidden = false;
      statusBox.textContent = "Something went wrong reaching the agent.";
    });
}

function render(data) {
  document.getElementById("answer-text").textContent = data.answer;

  const datasets = document.getElementById("datasets");
  datasets.innerHTML = "";
  (data.datasets || []).forEach(function (name) {
    const badge = document.createElement("span");
    badge.className = "badge";
    badge.textContent = name;
    datasets.appendChild(badge);
  });

  const verify = document.getElementById("verify");
  if (data.verification && data.verification.notes && data.verification.notes.length) {
    const label = data.verification.passed
      ? '<span class="ok">Verification passed.</span> '
      : '<span class="warn">Verification flag.</span> ';
    verify.innerHTML = label + data.verification.notes.join(" ");
  } else {
    verify.innerHTML = "";
  }

  const trace = document.getElementById("trace");
  trace.innerHTML = "";
  (data.trace || []).forEach(function (step) {
    const item = document.createElement("li");
    const name = document.createElement("span");
    name.className = "tool-name";
    name.textContent = step.tool;
    const summary = document.createElement("span");
    summary.className = "tool-summary";
    summary.textContent = "  " + step.summary;
    item.appendChild(name);
    item.appendChild(summary);
    trace.appendChild(item);
  });

  const modeNote = document.getElementById("mode-note");
  modeNote.textContent = data.mode === "gemini"
    ? "planned by Gemini"
    : "planned by the offline engine";

  const sql = document.getElementById("sql");
  sql.textContent = data.sql ? data.sql : "No query was run.";

  renderTable(data.result);

  resultBox.hidden = false;
  resultBox.scrollIntoView({ behavior: "smooth", block: "start" });
}

function renderTable(result) {
  const wrap = document.getElementById("table-wrap");
  wrap.innerHTML = "";
  if (!result || !result.ok || !result.columns || !result.columns.length) {
    wrap.textContent = "No rows.";
    return;
  }

  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  const numericColumn = result.columns.map(function (_, index) {
    return result.rows.every(function (row) {
      return row[index] === null || typeof row[index] === "number";
    });
  });

  result.columns.forEach(function (column, index) {
    const th = document.createElement("th");
    th.textContent = column;
    if (numericColumn[index]) { th.className = "numeric"; }
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  result.rows.forEach(function (row) {
    const tr = document.createElement("tr");
    row.forEach(function (value, index) {
      const td = document.createElement("td");
      td.textContent = value === null ? "" : formatValue(value);
      if (numericColumn[index]) { td.className = "numeric"; }
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  wrap.appendChild(table);

  if (result.truncated) {
    const note = document.createElement("p");
    note.className = "mode-note";
    note.textContent = "Showing the first " + result.rows.length + " rows.";
    wrap.appendChild(note);
  }
}

function formatValue(value) {
  if (typeof value === "number" && !Number.isInteger(value)) {
    return value.toLocaleString(undefined, { maximumFractionDigits: 3 });
  }
  if (typeof value === "number") {
    return value.toLocaleString();
  }
  return value;
}
