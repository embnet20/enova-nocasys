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
