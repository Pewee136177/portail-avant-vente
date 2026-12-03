(() => {
  const form = document.getElementById("quote-form");
  if (!form) return;

  const simulation = document.getElementById("simulation");
  const steps = [...form.querySelectorAll("[data-step]")];
  const panels = [...form.querySelectorAll("[data-panel]")];
  const prev = form.querySelector("[data-prev]");
  const next = form.querySelector("[data-next]");
  const save = form.querySelector("[data-save]");
  const review = form.querySelector("[data-review]");
  const currency = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR" });
  let current = 0;
  let timer;
  let controller;
  let sequence = 0;
  let dirty = false;

  function element(tag, value, className) {
    const node = document.createElement(tag);
    node.textContent = value;
    if (className) node.className = className;
    return node;
  }

  function line(label, value) {
    const row = document.createElement("div");
    row.append(element("dt", label), element("dd", value));
    return row;
  }

  function displayAnswers() {
    review.replaceChildren();
    for (const field of form.querySelectorAll(".field input, .field select")) {
      let value = field.value;
      if (field.tagName === "SELECT" && value) value = field.selectedOptions[0].textContent;
      if (field.type === "date" && field.valueAsDate) {
        value = field.valueAsDate.toLocaleDateString("fr-FR", { timeZone: "UTC" });
      }
      review.append(line(field.labels[0].textContent.replace(/\s*:\s*$/, ""), value || "À compléter"));
    }
    review.hidden = false;
  }

  function showStep(index, focus = true) {
    current = index;
    for (const [i, panel] of panels.entries()) {
      panel.hidden = i !== index;
      steps[i].setAttribute("aria-current", i === index ? "step" : "false");
      steps[i].classList.toggle("visited", i < index);
    }
    const last = index === panels.length - 1;
    prev.hidden = index === 0;
    next.hidden = last;
    save.hidden = !last;
    if (last) displayAnswers();
    if (focus) panels[index].querySelector("h2").focus();
  }

  for (const [index, button] of steps.entries()) {
    button.addEventListener("click", () => showStep(index));
  }
  function firstInvalid(scope, allowMissing = false) {
    return [...scope.querySelectorAll("input:invalid, select:invalid")].find(field =>
      !allowMissing || !field.hasAttribute("data-may-defer") || !field.validity.valueMissing || field.validity.badInput
    );
  }

  prev.addEventListener("click", () => showStep(current - 1));
  next.addEventListener("click", () => {
    const invalid = firstInvalid(panels[current], true);
    if (invalid) invalid.reportValidity();
    else showStep(current + 1);
  });

  function renderPrice(data) {
    const lines = document.createElement("dl");
    lines.className = "price-lines";
    for (const sale of data.sales) lines.append(line(sale.label, currency.format(sale.amount)));
    simulation.replaceChildren(
      element("p", "Prix de vente estimé", "price-caption"),
      element("strong", currency.format(data.price), "quote-total"),
      lines
    );
    for (const warning of data.warnings) simulation.append(element("p", warning, "warning"));
    if (data.demo) simulation.append(element("small", "Tarifs de démonstration."));
  }

  async function simulate(id) {
    if (form.querySelector("input:invalid, select:invalid")) {
      simulation.replaceChildren(element("p", "Choisissez une prestation et complétez les champs requis pour calculer le prix.", "muted"));
      return;
    }
    controller = new AbortController();
    const body = new FormData(form);
    body.set("intent", "preview");
    try {
      const response = await fetch(form.action, {
        method: "POST", body, credentials: "same-origin",
        headers: { Accept: "application/json" }, signal: controller.signal,
      });
      if (!(response.headers.get("content-type") || "").includes("application/json")) throw Error();
      const data = await response.json();
      if (id !== sequence) return;
      if (response.ok) renderPrice(data);
      else {
        const errors = Object.values(data.errors || {}).flat().map(e => element("p", e.message, "warning"));
        simulation.replaceChildren(...(errors.length ? errors : [element("p", "Simulation indisponible.")]));
      }
    } catch (error) {
      if (error.name !== "AbortError" && id === sequence) {
        simulation.replaceChildren(element("p", "Simulation indisponible. Vous pouvez relancer le calcul.", "muted"));
        const retry = element("button", "Recalculer", "secondary");
        retry.type = "button";
        retry.addEventListener("click", schedule);
        simulation.append(retry);
      }
    }
  }

  function schedule() {
    const id = ++sequence;
    clearTimeout(timer);
    if (controller) controller.abort();
    simulation.replaceChildren(element("p", "Calcul en cours…", "muted"));
    timer = setTimeout(() => simulate(id), 280);
  }

  form.querySelector("[data-steps]").hidden = false;
  form.querySelector("[data-simulate]").hidden = true;
  form.noValidate = true;
  const errorIndex = panels.findIndex(panel => panel.querySelector(".errorlist"));
  showStep(Math.max(0, errorIndex), false);
  form.addEventListener("input", () => { dirty = true; schedule(); });
  form.addEventListener("submit", event => {
    const partial = Boolean(event.submitter?.formNoValidate);
    const invalid = firstInvalid(form, partial);
    if (invalid) {
      event.preventDefault();
      showStep(panels.indexOf(invalid.closest("[data-panel]")));
      invalid.reportValidity();
    } else if (!partial && current < panels.length - 1) {
      event.preventDefault();
      showStep(current + 1);
    } else {
      dirty = false;
    }
  });
  window.addEventListener("beforeunload", event => {
    if (dirty) { event.preventDefault(); event.returnValue = ""; }
  });
  schedule();
})();
