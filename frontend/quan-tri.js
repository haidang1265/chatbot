/* Trang quản trị: xem lớp, sửa sĩ số, đóng/mở lớp và đợt đăng ký, hủy đăng ký kèm lý do. Quyền do máy chủ kiểm ở từng yêu cầu. */
const $ = (id) => document.getElementById(id), K = "ma_dang_nhap";
const el = (t, c, s) => { const e = document.createElement(t); if (c) e.className = c; if (s != null) e.textContent = s; return e; };
const nut = (s, c, f) => { const b = el("button", "nut " + (c || ""), s); b.type = "button"; b.onclick = f; return b; };
let lop = [], the = "lop", huyId = null;
function bao(s) { const t = $("thong-bao"); t.textContent = s; t.classList.add("hien"); clearTimeout(bao.h); bao.h = setTimeout(() => t.classList.remove("hien"), 3200); }
const gioDep = (s) => { const m = /^(\d+)-(\d+)-(\d+)T(\d+:\d+)/.exec(s || ""); return m ? `${m[4]} ${m[3]}/${m[2]}/${m[1]}` : ""; };

async function goi(url, body) {                             // trả dữ liệu; lỗi thì ném câu để hiện cho người dùng
  let r;
  try {
    r = await fetch(url, {method: body ? "POST" : "GET", cache: "no-store", headers: {"Content-Type": "application/json", "X-Dang-Nhap": sessionStorage.getItem(K) || ""}, body: body ? JSON.stringify(body) : undefined});
  } catch (e) { throw new Error("Chưa kết nối được máy chủ. Bạn thử lại sau ít giây nhé."); }
  const d = await r.json().catch(() => ({}));
  if (r.ok) return d;
  if ((r.status === 401 || r.status === 403) && url !== "/dang-nhap") hienVao(d.loi || d.detail);
  throw new Error(typeof d.detail === "string" ? d.detail : d.loi || "Giá trị chưa hợp lệ.");
}
function hienVao(loi) { $("vao").hidden = false; $("trong").hidden = $("ra").hidden = true; $("loi").textContent = loi || ""; $("ten").focus(); }
$("vao").addEventListener("submit", async (e) => {
  e.preventDefault(); $("loi").textContent = "";
  try {
    const d = await goi("/dang-nhap", {ten: $("ten").value.trim(), mat_khau: $("mk").value});
    if (d.vai_tro !== "admin") { $("loi").textContent = "Đây là tài khoản sinh viên. Hãy đăng nhập ở trang trợ lý."; return; }
    sessionStorage.setItem(K, d.ma); $("mk").value = ""; await tai();
  } catch (x) { $("loi").textContent = x.message; }
});
$("ra").onclick = async () => { try { await goi("/dang-xuat", {}); } catch (e) {} sessionStorage.removeItem(K); hienVao(); };

async function tai() {
  const d = await goi("/quan-tri/lop"); lop = d.lop;
  $("vao").hidden = true; $("trong").hidden = $("ra").hidden = false;
  $("dot").classList.toggle("mo", d.dot_mo); $("dot-chu").textContent = d.dot_mo ? "Đợt đăng ký đang mở" : "Đợt đăng ký đang đóng";
  $("dot-so").textContent = `${d.so_sinh_vien} sinh viên, ${d.so_luot} lượt đăng ký, ${lop.length} lớp`;
  $("dot-nut").textContent = d.dot_mo ? "Đóng đợt đăng ký" : "Mở đợt đăng ký"; $("dot-nut").onclick = () => lam("/quan-tri/dot", {mo: !d.dot_mo}, d.dot_mo ? "Đã đóng đợt đăng ký" : "Đã mở đợt đăng ký");
  veLop();
  if (the === "luot") veLuot(await goi("/quan-tri/dang-ky")); if (the === "nk") veNk(await goi("/quan-tri/thao-tac"));
}
async function lam(url, body, xong) { try { await goi(url, body); bao(xong); } catch (e) { bao(e.message); } try { await tai(); } catch (e) {} }

const bo = (s) => s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d");
function veLop() {
  const t = bo($("tim").value.trim()), ds = lop.filter(x => (!t || bo(x.ten + " " + x.ma_lop + " " + x.nhan).includes(t)) && (!$("chi-co").checked || x.tai_day)), b = $("b-lop"); b.replaceChildren();
  $("dem").textContent = `${ds.length} lớp`;
  ds.forEach(x => {
    const h = el("tr", x.dong ? "dong" : ""), ten = el("td", null, x.ten); ten.appendChild(el("small", null, x.nhan + (x.dong ? ". Đang đóng" : "")));
    const dk = el("td", "so", String(x.da_dang_ky)); if (x.tai_day) dk.appendChild(el("small", null, `${x.tai_day} tại đây`));
    const f = el("form", "si-so"), o = el("input"), luu = el("button", "nut", "Lưu"); o.type = "number"; o.min = Math.max(1, x.da_dang_ky); o.max = 1000; o.required = true; o.value = x.si_so; o.setAttribute("aria-label", "Sĩ số " + x.ten + " " + x.nhan);
    luu.type = "submit"; luu.hidden = true; o.oninput = () => { luu.hidden = +o.value === x.si_so; }; f.append(o, luu); f.onsubmit = (e) => { e.preventDefault(); lam("/quan-tri/lop", {ma_lop: x.ma_lop, si_so: +o.value}, "Đã đổi sĩ số"); };
    const ss = el("td"); ss.appendChild(f);
    const c = el("td", "phai"); c.appendChild(nut(x.dong ? "Mở lại" : "Đóng lớp", "", () => lam("/quan-tri/lop", {ma_lop: x.ma_lop, dong: !x.dong}, x.dong ? "Đã mở lại lớp" : "Đã đóng lớp")));
    h.append(ten, el("td", null, x.gio), dk, ss, el("td", "so" + (x.con ? "" : " het"), String(x.con)), c); b.appendChild(h);
  });
  if (!ds.length) trong(b, 6, "Không có lớp nào khớp.");
}
function trong(b, n, s) { const h = el("tr"), o = el("td", "trong", s); o.colSpan = n; h.appendChild(o); b.appendChild(h); }
function veLuot(ds) {
  const b = $("b-luot"); b.replaceChildren(); if (!ds.length) return trong(b, 5, "Chưa có sinh viên nào đăng ký.");
  ds.forEach(x => {
    const h = el("tr"), sv = el("td", null, x.ho_ten), m = el("td", null, x.ten), c = el("td", "phai"); sv.appendChild(el("small", null, x.ten_dang_nhap)); m.appendChild(el("small", null, `${x.nhan}: ${x.gio}`));
    c.appendChild(nut("Hủy", "xoa", () => { huyId = x.id; $("huy-gi").textContent = `${x.ten} (${x.nhan}) của ${x.ho_ten}`; $("ly-do").value = ""; $("hop-huy").showModal(); }));
    h.append(sv, m, el("td", "luc", x.phieu), el("td", "luc", gioDep(x.luc)), c); b.appendChild(h);
  });
}
function veNk(ds) { const b = $("b-nk"); b.replaceChildren(); if (!ds.length) return trong(b, 3, "Chưa có thao tác nào."); ds.forEach(x => { const h = el("tr"); h.append(el("td", "luc", gioDep(x.luc)), el("td", null, x.ai), el("td", null, x.viec)); b.appendChild(h); }); }
$("thoi").onclick = () => $("hop-huy").close();
$("form-huy").addEventListener("submit", (e) => { e.preventDefault(); $("hop-huy").close(); lam("/quan-tri/huy", {id: huyId, ly_do: $("ly-do").value}, "Đã hủy đăng ký"); });
$("tim").oninput = $("chi-co").onchange = veLop;
document.querySelectorAll("[data-the]").forEach(b => b.onclick = async () => {
  the = b.dataset.the; document.querySelectorAll("[data-the]").forEach(x => x.setAttribute("aria-selected", String(x === b)));
  ["lop", "luot", "nk"].forEach(k => { $("the-" + k).hidden = k !== the; }); try { await tai(); } catch (e) { bao(e.message); }
});
if (sessionStorage.getItem(K)) tai().catch(() => hienVao()); else hienVao();
