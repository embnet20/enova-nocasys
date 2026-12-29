(function () {
  var popup = document.getElementById("call-popup");
  if (!popup) return;
  var numberEl = document.getElementById("call-popup-number");
  var customerEl = document.getElementById("call-popup-customer");
  var queueEl = document.getElementById("call-popup-queue");
  var timeEl = document.getElementById("call-popup-time");
  var countEl = document.getElementById("call-popup-count");
  var form = document.getElementById("call-popup-form");
  var dismissBtn = document.getElementById("call-popup-dismiss");
  var toggleBtn = document.getElementById("call-popup-toggle");
  var panel = document.getElementById("call-popup-panel");

  function setOpen(open) {
    if (!panel || !toggleBtn) return;
    panel.hidden = !open;
    toggleBtn.setAttribute("aria-expanded", open ? "true" : "false");
    popup.classList.toggle("is-open", open);
  }

  var dismissed = [];
  try {
    var raw = sessionStorage.getItem("dismissedCallIds");
    if (raw) dismissed = JSON.parse(raw) || [];
  } catch (e) {
    dismissed = [];
  }
  var currentCallId = null;

  function saveDismissed() {
    try {
      sessionStorage.setItem(
        "dismissedCallIds",
        JSON.stringify(dismissed.slice(-30))
      );
    } catch (e) {}
  }

  function render(data) {
    var calls = (data.calls || []).filter(function (call) {
      return dismissed.indexOf(call.id) === -1;
    });
    if (!calls.length) {
      popup.hidden = true;
      currentCallId = null;
      setOpen(false);
      return;
    }
    var call = calls[0];
    if (currentCallId !== call.id) setOpen(false);
    currentCallId = call.id;
    numberEl.textContent = call.caller_number || "—";
    if (call.customer_matched) {
      customerEl.textContent =
        "مشتری: " +
        (call.customer_name || "—") +
        (call.customer_code ? " (" + call.customer_code + ")" : "");
      customerEl.className = "call-popup-customer is-known";
    } else {
      customerEl.textContent = "شماره ناشناس";
      customerEl.className = "call-popup-customer is-unknown";
    }
    queueEl.textContent = call.queue_name
      ? "صف: " + call.queue_name + " (" + call.queue_number + ")"
      : call.queue_number
      ? "صف: " + call.queue_number
      : "";
    timeEl.textContent = call.created_at ? "زمان: " + call.created_at : "";
    countEl.textContent =
      calls.length > 1 ? "(" + calls.length + " تماس در انتظار)" : "";
    form.setAttribute("action", "/calls/" + call.id + "/receive");
    popup.hidden = false;
  }

  function poll() {
    fetch("/api/calls/pending", {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    })
      .then(function (res) {
        if (!res.ok) throw new Error("pending failed");
        return res.json();
      })
      .then(render)
      .catch(function () {});
  }

  if (toggleBtn) {
    toggleBtn.addEventListener("click", function () {
      setOpen(panel ? panel.hidden : false);
    });
  }

  if (dismissBtn) {
    dismissBtn.addEventListener("click", function () {
      if (currentCallId !== null && dismissed.indexOf(currentCallId) === -1) {
        dismissed.push(currentCallId);
        saveDismissed();
      }
      popup.hidden = true;
      setOpen(false);
    });
  }

  poll();
  setInterval(poll, 3000);
})();
