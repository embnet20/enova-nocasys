(function () {
  function updateCount() {
    var boxes = document.querySelectorAll('input[name="ips"][form="assign-form"]');
    if (!boxes.length) return;
    var count = 0;
    boxes.forEach(function (cb) {
      if (cb.checked) count += 1;
    });
    var label = document.getElementById("selected-count");
    if (label) label.textContent = count + " IP انتخاب شده";
    var all = document.getElementById("select-free-all");
    if (all) all.checked = count > 0 && count === boxes.length;
  }

  document.querySelectorAll("[data-customer-search]").forEach(function (input) {
    var select = document.getElementById(input.getAttribute("data-customer-search"));
    if (!select) return;
    input.addEventListener("input", function () {
      var q = input.value.trim().toLowerCase();
      Array.prototype.forEach.call(select.options, function (opt) {
        if (!opt.value) {
          opt.hidden = false;
          return;
        }
        opt.hidden = Boolean(q) && opt.textContent.toLowerCase().indexOf(q) === -1;
      });
    });
  });

  document.querySelectorAll("select[data-services-map]").forEach(function (select) {
    var mapEl = document.getElementById(select.getAttribute("data-services-map"));
    var customerSelect = document.getElementById(
      select.getAttribute("data-customer-select")
    );
    if (!mapEl || !customerSelect) return;
    var data = {};
    try {
      data = JSON.parse(mapEl.textContent || "{}");
    } catch (e) {
      data = {};
    }
    function fill() {
      var current = select.value;
      var rows = data[customerSelect.value] || [];
      select.innerHTML = "";
      var placeholder = document.createElement("option");
      placeholder.value = "";
      placeholder.textContent = rows.length
        ? "— انتخاب سرویس —"
        : "— ابتدا مشتری را انتخاب کنید —";
      select.appendChild(placeholder);
      rows.forEach(function (row) {
        var opt = document.createElement("option");
        opt.value = String(row.id);
        opt.textContent = row.label;
        if (String(row.id) === current) opt.selected = true;
        select.appendChild(opt);
      });
    }
    customerSelect.addEventListener("change", fill);
    fill();
  });

  // انتخاب سرویس با نمایش اطلاعات کامل (صفحهٔ ثبت تماس دستی)
  document.querySelectorAll("[data-service-picker]").forEach(function (box) {
    var mapEl = document.getElementById(box.getAttribute("data-service-picker"));
    var customerSelect = document.getElementById(
      box.getAttribute("data-customer-select")
    );
    if (!mapEl || !customerSelect) return;
    var hintEl = document.querySelector(
      "[data-picker-hint][data-picker-owner='" + box.id + "']"
    );
    var callerInput = box.getAttribute("data-caller-input")
      ? document.getElementById(box.getAttribute("data-caller-input"))
      : null;
    var data = {};
    try {
      data = JSON.parse(mapEl.textContent || "{}");
    } catch (e) {
      data = {};
    }

    function appendLine(container, text) {
      var span = document.createElement("span");
      span.textContent = text;
      container.appendChild(span);
    }

    function render(preferred) {
      var rows = data[customerSelect.value] || [];
      var checked = box.querySelector('input[name="service_id"]:checked');
      var keep = preferred !== undefined ? String(preferred) : checked ? checked.value : "";
      box.innerHTML = "";
      if (hintEl) hintEl.hidden = rows.length > 0;
      if (!rows.length) return;
      rows.forEach(function (row) {
        var label = document.createElement("label");
        label.className = "service-pick";
        var radio = document.createElement("input");
        radio.type = "radio";
        radio.name = "service_id";
        radio.value = String(row.id);
        if (String(row.id) === keep) radio.checked = true;
        var body = document.createElement("div");
        body.className = "service-pick-body";
        var head = document.createElement("div");
        head.className = "service-pick-head";
        var strong = document.createElement("strong");
        var code = document.createElement("code");
        code.textContent = row.code || row.label || "";
        strong.appendChild(code);
        head.appendChild(strong);
        [
          row.service_type,
          row.bandwidth_mbps ? row.bandwidth_mbps + " مگ" : "",
          row.medium,
        ].forEach(function (text) {
          if (!text) return;
          var chip = document.createElement("span");
          chip.className = "chip";
          chip.textContent = text;
          head.appendChild(chip);
        });
        body.appendChild(head);
        var info = document.createElement("div");
        info.className = "service-pick-info";
        if (row.station_ip) appendLine(info, "IP Station: " + row.station_ip);
        if (row.ap_ip) appendLine(info, "IP AP: " + row.ap_ip);
        if (row.contacts) appendLine(info, "رابط‌ها: " + row.contacts);
        if (row.address) appendLine(info, "آدرس: " + row.address);
        body.appendChild(info);
        label.appendChild(radio);
        label.appendChild(body);
        box.appendChild(label);
      });
      var none = document.createElement("label");
      none.className = "service-pick";
      var noneRadio = document.createElement("input");
      noneRadio.type = "radio";
      noneRadio.name = "service_id";
      noneRadio.value = "";
      if (!keep) noneRadio.checked = true;
      var noneBody = document.createElement("div");
      noneBody.className = "service-pick-body";
      var noneHead = document.createElement("div");
      noneHead.className = "service-pick-head";
      var noneStrong = document.createElement("strong");
      noneStrong.textContent = "بدون سرویس";
      noneHead.appendChild(noneStrong);
      noneBody.appendChild(noneHead);
      none.appendChild(noneRadio);
      none.appendChild(noneBody);
      box.appendChild(none);
    }

    customerSelect.addEventListener("change", function () {
      render("");
    });
    render("");

    // تطبیق شماره تماس‌گیرنده با رابط سرویس/مشتری و پیش‌انتخاب سرویس
    if (callerInput) {
      callerInput.addEventListener("change", function () {
        var caller = callerInput.value.trim();
        if (!caller) return;
        fetch("/api/calls/match?caller=" + encodeURIComponent(caller), {
          credentials: "same-origin",
          headers: { Accept: "application/json" },
        })
          .then(function (res) {
            if (!res.ok) throw new Error("match failed");
            return res.json();
          })
          .then(function (result) {
            if (result.customer_id) {
              customerSelect.value = String(result.customer_id);
              render(result.service_id ? String(result.service_id) : "");
            } else if (result.service_id) {
              render(String(result.service_id));
            }
          })
          .catch(function () {});
      });
    }
  });

  document.querySelectorAll("[data-check-form]").forEach(function (box) {
    box.addEventListener("change", function () {
      var formId = box.getAttribute("data-check-form");
      document
        .querySelectorAll('input[name="ips"][form="' + formId + '"]')
        .forEach(function (cb) {
          cb.checked = box.checked;
        });
      updateCount();
    });
  });

  document
    .querySelectorAll('input[name="ips"][form="assign-form"]')
    .forEach(function (cb) {
      cb.addEventListener("change", updateCount);
    });
  updateCount();

  // اختصاص سابنت: نمایش IPهای سابنت انتخاب‌شده (به‌جز شبکه و برادکست) با انتخاب نقش
  var subnetSelect = document.getElementById("subnet-cidr");
  var rolesBox = document.getElementById("subnet-ip-roles");
  if (subnetSelect && rolesBox) {
    var ipsMap = {};
    var roles = [];
    try {
      ipsMap = JSON.parse(
        (document.getElementById("subnet-ips-map") || {}).textContent || "{}"
      );
      roles = JSON.parse(
        (document.getElementById("ip-role-options") || {}).textContent || "[]"
      );
    } catch (e) {
      ipsMap = {};
      roles = [];
    }
    function renderSubnetIps() {
      rolesBox.innerHTML = "";
      var ips = ipsMap[subnetSelect.value] || [];
      ips.forEach(function (ip) {
        var row = document.createElement("label");
        row.className = "field";
        row.style.minWidth = "180px";
        var title = document.createElement("span");
        title.innerHTML = "IP <code>" + ip + "</code>";
        row.appendChild(title);

        var hidden = document.createElement("input");
        hidden.type = "hidden";
        hidden.name = "subnet_ip";
        hidden.value = ip;
        row.appendChild(hidden);

        var select = document.createElement("select");
        select.name = "subnet_role";
        var empty = document.createElement("option");
        empty.value = "";
        empty.textContent = "— بدون نقش —";
        select.appendChild(empty);
        roles.forEach(function (role) {
          var opt = document.createElement("option");
          opt.value = role.code;
          opt.textContent = role.label;
          select.appendChild(opt);
        });
        row.appendChild(select);
        rolesBox.appendChild(row);
      });
    }
    subnetSelect.addEventListener("change", renderSubnetIps);
    renderSubnetIps();
  }
})();
