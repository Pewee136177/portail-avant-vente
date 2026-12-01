(() => {
  const form = document.getElementById("quote-form");
  if (!form) return;
  const panel = document.getElementById("simulation");
  const price = new Intl.NumberFormat("fr-FR", {style:"currency",currency:"EUR"});
  let timer, controller, sequence = 0;
  function text(tag, value, cls) {
    const node = document.createElement(tag);
    node.textContent = value;
    if (cls) node.className = cls;
    return node;
  }
  async function simulate(id) {
    if (!form.checkValidity()) { panel.replaceChildren(text("p","Complétez les champs requis pour calculer le prix.")); return; }
    controller = new AbortController();
    const body = new FormData(form);
    body.set("intent","preview");
    try {
      const response = await fetch(form.action || window.location.href,{method:"POST",body,credentials:"same-origin",headers:{Accept:"application/json"},signal:controller.signal});
      if (id !== sequence) return;
      if (!(response.headers.get("content-type") || "").includes("application/json")) throw Error("session");
      const data = await response.json();
      if (id !== sequence) return;
      if (!response.ok) {
        const errors = Object.values(data.errors || {}).flat().map(x=>text("p",x.message,"warning"));
        panel.replaceChildren(...(errors.length ? errors : [text("p","La simulation est indisponible.")]));
        return;
      }
      const lines = data.sales.map(l => text("p",l.label+" · "+price.format(l.amount)));
      const warnings = data.warnings.map(w=>text("p",w,"warning"));
      panel.replaceChildren(text("strong",price.format(data.price),"quote-total"),...lines,...warnings);
      if (data.demo) panel.append(text("small","Tarifs de démonstration."));
    } catch (e) {
      if (e.name !== "AbortError" && id === sequence) panel.replaceChildren(text("p","Simulation indisponible. Les réponses sont encore dans le formulaire."));
    }
  }
  function schedule() {
    sequence++; const id=sequence;
    clearTimeout(timer);
    if (controller) controller.abort();
    panel.replaceChildren(text("p","Calcul en cours…"));
    timer=setTimeout(()=>simulate(id),300);
  }
  let dirty = false;
  form.addEventListener("input",() => { dirty=true; schedule(); });
  form.addEventListener("submit",() => { dirty=false; });
  window.addEventListener("beforeunload",event => {
    if (dirty) { event.preventDefault(); event.returnValue=""; }
  });
  form.addEventListener("change",schedule);
  schedule();
})();
