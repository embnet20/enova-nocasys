/* تقویم شمسی (جلالی): تبدیل تاریخ و انتخابگر تاریخ برای ورودی‌های data-jalali */
(function () {
  "use strict";

  var MONTHS = [
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"
  ];
  var WEEKDAYS = ["ش", "ی", "د", "س", "چ", "پ", "ج"];
  var FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩";

  function div(a, b) { return ~~(a / b); }

  function g2j(gy, gm, gd) {
    var g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334];
    var jy, gy2, days, jm, jd;
    if (gy > 1600) { jy = 979; gy -= 1600; } else { jy = 0; gy -= 621; }
    gy2 = gm > 2 ? gy + 1 : gy;
    days = 365 * gy + div(gy2 + 3, 4) - div(gy2 + 99, 100) + div(gy2 + 399, 400) - 80 + gd + g_d_m[gm - 1];
    jy += 33 * div(days, 12053);
    days %= 12053;
    jy += 4 * div(days, 1461);
    days %= 1461;
    if (days > 365) {
      jy += div(days - 1, 365);
      days = (days - 1) % 365;
    }
    if (days < 186) {
      jm = 1 + div(days, 31);
      jd = 1 + (days % 31);
    } else {
      jm = 7 + div(days - 186, 30);
      jd = 1 + ((days - 186) % 30);
    }
    return [jy, jm, jd];
  }

  function j2g(jy, jm, jd) {
    var gy, days, gd, gm, leap, sal_a;
    jy += 1595;
    days = -355668 + 365 * jy + div(jy, 33) * 8 + div((jy % 33) + 3, 4) + jd +
      (jm < 7 ? (jm - 1) * 31 : (jm - 7) * 30 + 186);
    gy = 400 * div(days, 146097);
    days %= 146097;
    if (days > 36524) {
      days -= 1;
      gy += 100 * div(days, 36524);
      days %= 36524;
      if (days >= 365) { days += 1; }
    }
    gy += 4 * div(days, 1461);
    days %= 1461;
    if (days > 365) {
      gy += div(days - 1, 365);
      days = (days - 1) % 365;
    }
    gd = days + 1;
    leap = (gy % 4 === 0 && gy % 100 !== 0) || gy % 400 === 0;
    sal_a = [0, 31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31, 0];
    gm = 0;
    while (gm < 13 && gd > sal_a[gm]) { gd -= sal_a[gm]; gm++; }
    return [gy, gm, gd];
  }

  function isLeapJalali(jy) {
    var g1 = j2g(jy, 1, 1);
    var g2 = j2g(jy + 1, 1, 1);
    var d1 = Date.UTC(g1[0], g1[1] - 1, g1[2]);
    var d2 = Date.UTC(g2[0], g2[1] - 1, g2[2]);
    return Math.round((d2 - d1) / 86400000) === 366;
  }

  function monthLength(jy, jm) {
    if (jm <= 6) { return 31; }
    if (jm <= 11) { return 30; }
    return isLeapJalali(jy) ? 30 : 29;
  }

  function pad2(n) { return (n < 10 ? "0" : "") + n; }

  function normalizeDigits(text) {
    return String(text || "").replace(/[۰-۹٠-٩]/g, function (ch) {
      return String(FA_DIGITS.indexOf(ch) % 10);
    }).trim();
  }

  function todayJalali() {
    var now = new Date();
    var j = g2j(now.getFullYear(), now.getMonth() + 1, now.getDate());
    return { jy: j[0], jm: j[1], jd: j[2] };
  }

  function parseJalaliText(text) {
    var s = normalizeDigits(text).replace(/[-.]/g, "/").replace(/\s+/g, "");
    var m = s.match(/^(\d{4})\/(\d{1,2})\/(\d{1,2})$/);
    if (!m) { return null; }
    var jy = +m[1], jm = +m[2], jd = +m[3];
    if (jm < 1 || jm > 12 || jd < 1 || jd > monthLength(jy, jm)) { return null; }
    return { jy: jy, jm: jm, jd: jd };
  }

  function formatJalali(jy, jm, jd) {
    return jy + "/" + pad2(jm) + "/" + pad2(jd);
  }

  var pickers = [];

  function closeAll(except) {
    pickers.forEach(function (p) {
      if (p !== except) { p.close(); }
    });
  }

  function createPicker(input) {
    var wrap = document.createElement("div");
    wrap.className = "dp-wrap";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);

    var toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "dp-toggle";
    toggle.title = "انتخاب تاریخ شمسی";
    toggle.setAttribute("aria-label", "انتخاب تاریخ شمسی");
    toggle.textContent = "📅";
    wrap.appendChild(toggle);

    var popup = document.createElement("div");
    popup.className = "dp-popup";
    popup.hidden = true;
    document.body.appendChild(popup);

    var view = { jy: 0, jm: 0 };
    var selected = null;
    var opened = false;

    function setViewFromValue() {
      selected = parseJalaliText(input.value);
      var base = selected || todayJalali();
      view.jy = base.jy;
      view.jm = base.jm;
    }

    function shiftMonth(delta) {
      var m = view.jm + delta;
      var y = view.jy;
      if (m < 1) { m = 12; y -= 1; }
      if (m > 12) { m = 1; y += 1; }
      view.jy = y;
      view.jm = m;
      render();
    }

    function commit(d) {
      input.value = formatJalali(d.jy, d.jm, d.jd);
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
      close();
    }

    function render() {
      var today = todayJalali();
      var jy = view.jy, jm = view.jm;
      var len = monthLength(jy, jm);
      var g = j2g(jy, jm, 1);
      var jsDay = new Date(g[0], g[1] - 1, g[2]).getDay();
      var offset = (jsDay + 1) % 7;

      var years = "";
      for (var y = today.jy - 100; y <= today.jy + 10; y++) {
        years += '<option value="' + y + '"' + (y === jy ? " selected" : "") + ">" + y + "</option>";
      }
      var months = "";
      for (var m = 1; m <= 12; m++) {
        months += '<option value="' + m + '"' + (m === jm ? " selected" : "") + ">" + MONTHS[m - 1] + "</option>";
      }

      var cells = "";
      for (var i = 0; i < offset; i++) {
        cells += '<span class="dp-day dp-empty"></span>';
      }
      for (var d = 1; d <= len; d++) {
        var cls = "dp-day";
        if (jy === today.jy && jm === today.jm && d === today.jd) { cls += " today"; }
        if (selected && selected.jy === jy && selected.jm === jm && selected.jd === d) { cls += " selected"; }
        cells += '<button type="button" class="' + cls + '" data-day="' + d + '">' + d + "</button>";
      }

      var dow = "";
      for (var w = 0; w < 7; w++) {
        dow += '<span class="dp-dow">' + WEEKDAYS[w] + "</span>";
      }

      popup.innerHTML =
        '<div class="dp-head">' +
          '<button type="button" class="dp-navbtn" data-nav="prev" title="ماه قبل">›</button>' +
          '<div class="dp-selects">' +
            '<select data-role="month" aria-label="ماه">' + months + "</select>" +
            '<select data-role="year" aria-label="سال">' + years + "</select>" +
          "</div>" +
          '<button type="button" class="dp-navbtn" data-nav="next" title="ماه بعد">‹</button>' +
        "</div>" +
        '<div class="dp-grid">' + dow + cells + "</div>" +
        '<div class="dp-foot">' +
          '<button type="button" data-role="today">امروز</button>' +
          '<button type="button" data-role="clear">پاک کردن</button>' +
        "</div>";

      bindPopup();
    }

    function bindPopup() {
      var prev = popup.querySelector('[data-nav="prev"]');
      var next = popup.querySelector('[data-nav="next"]');
      var monthSelect = popup.querySelector('[data-role="month"]');
      var yearSelect = popup.querySelector('[data-role="year"]');
      var todayBtn = popup.querySelector('[data-role="today"]');
      var clearBtn = popup.querySelector('[data-role="clear"]');

      prev.addEventListener("click", function () { shiftMonth(-1); });
      next.addEventListener("click", function () { shiftMonth(1); });
      monthSelect.addEventListener("change", function () { view.jm = +this.value; render(); });
      yearSelect.addEventListener("change", function () { view.jy = +this.value; render(); });
      todayBtn.addEventListener("click", function () { commit(todayJalali()); });
      clearBtn.addEventListener("click", function () {
        input.value = "";
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
        close();
      });
      popup.querySelectorAll("[data-day]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          commit({ jy: view.jy, jm: view.jm, jd: +btn.getAttribute("data-day") });
        });
      });
    }

    function position() {
      var rect = input.getBoundingClientRect();
      var pw = popup.offsetWidth || 286;
      var ph = popup.offsetHeight || 320;
      var top = rect.bottom + 6;
      if (top + ph > window.innerHeight - 8 && rect.top - ph - 6 > 8) {
        top = rect.top - ph - 6;
      }
      var left = rect.left;
      if (left + pw > window.innerWidth - 8) { left = window.innerWidth - pw - 8; }
      if (left < 8) { left = 8; }
      popup.style.top = Math.max(top, 8) + "px";
      popup.style.left = left + "px";
    }

    function open() {
      if (opened || input.disabled || input.readOnly) { return; }
      closeAll(picker);
      setViewFromValue();
      render();
      opened = true;
      popup.hidden = false;
      position();
    }

    function close() {
      if (!opened) { return; }
      opened = false;
      popup.hidden = true;
    }

    function contains(node) {
      return wrap.contains(node) || popup.contains(node);
    }

    var picker = { open: open, close: close, contains: contains, isOpen: function () { return opened; } };
    pickers.push(picker);

    input.addEventListener("focus", open);
    input.addEventListener("click", open);
    toggle.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      if (opened) { close(); } else { open(); }
    });
  }

  document.addEventListener("mousedown", function (e) {
    pickers.forEach(function (p) {
      if (p.isOpen() && !p.contains(e.target)) { p.close(); }
    });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      pickers.forEach(function (p) { if (p.isOpen()) { p.close(); } });
    }
  });
  window.addEventListener("resize", function () {
    pickers.forEach(function (p) { if (p.isOpen()) { p.close(); } });
  });
  window.addEventListener("scroll", function () {
    pickers.forEach(function (p) { if (p.isOpen()) { p.close(); } });
  }, true);

  function enhance(input) {
    if (input.getAttribute("data-dp-ready")) { return; }
    input.setAttribute("data-dp-ready", "1");
    input.setAttribute("autocomplete", "off");
    createPicker(input);
  }

  function init() {
    document.querySelectorAll("input[data-jalali]").forEach(enhance);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
