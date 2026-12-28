/* Thanh bên: máy tính thu gọn thành dải biểu tượng, điện thoại là ngăn kéo. Nhớ trạng thái trên máy này. Nạp sau app.js. */
const K_BEN = "thanh_ben", HEP = window.matchMedia("(max-width: 860px)"), khung = $("app");
let ben = {thu: false, nho: true, tuy: false}, truocKhiMo = null, tam = false;       // tam: trang đăng ký cần chỗ rộng nên thu tạm, không đổi lựa chọn đã nhớ
try { ben = {...ben, ...JSON.parse(localStorage.getItem(K_BEN) || "{}")}; } catch (e) {}

const dangThu = () => ben.thu || tam;
function thuTam(b) { if (tam !== b) { tam = b; anMeo(); veBen(); } }
function veBen() {
  khung.classList.toggle("thu", dangThu());
  $("dong-mo").setAttribute("aria-expanded", !dangThu()); $("dong-mo").setAttribute("aria-label", HEP.matches ? "Đóng thanh bên" : dangThu() ? "Mở thanh bên" : "Thu gọn thanh bên");
  for (const m of ["nho", "tuy"]) { $("nut-" + m).setAttribute("aria-expanded", ben[m] && !(dangThu() && !HEP.matches)); $("gap-" + m).classList.toggle("mo", ben[m]); }
}
function doiBen(d) { if ("thu" in d) tam = false; ben = {...ben, ...d}; try { localStorage.setItem(K_BEN, JSON.stringify(ben)); } catch (e) {} anMeo(); veBen(); }

function moNgan(mo) {                                      // điện thoại
  if (mo === khung.classList.contains("mo-ngan")) return;
  khung.classList.toggle("mo-ngan", mo); $("mo-ngan").setAttribute("aria-expanded", mo); document.querySelector("main").inert = mo;
  if (mo) { truocKhiMo = document.activeElement; $("dong-mo").focus(); } else if ($("ben").contains(document.activeElement) && truocKhiMo) truocKhiMo.focus();
}
$("dong-mo").onclick = () => HEP.matches ? moNgan(false) : doiBen({thu: !dangThu()});
$("mo-ngan").onclick = () => moNgan(true);
$("man-che").onclick = () => moNgan(false);
$("moi-nho").onclick = () => $("moi").onclick();
document.addEventListener("keydown", (e) => { if (e.key === "Escape") moNgan(false); });
HEP.addEventListener("change", () => { moNgan(false); veBen(); });
for (const m of ["nho", "tuy"]) $("nut-" + m).onclick = () => dangThu() && !HEP.matches ? doiBen({thu: false, [m]: true}) : doiBen({[m]: !ben[m]});      // đang thu gọn: bấm biểu tượng là mở thanh bên đúng mục đó
$("ben").addEventListener("click", (e) => { const n = e.target.closest(".muc"); if (n && !n.hasAttribute("aria-expanded")) moNgan(false); }, true);                 // chọn một chức năng thì đóng ngăn kéo

/* nhãn nhỏ cạnh biểu tượng khi đang thu gọn */
function anMeo() { $("meo").classList.remove("hien"); }
function hienMeo(e) {
  const n = e.target.closest && e.target.closest(".muc, #dong-mo"); if (!n || !dangThu() || HEP.matches) return anMeo();
  const o = n.getBoundingClientRect(), chu = n.querySelector(".chu"); $("meo").textContent = chu ? chu.textContent : n.getAttribute("aria-label");
  $("meo").style.left = "72px"; $("meo").style.top = o.top + o.height / 2 + "px"; $("meo").classList.add("hien");
}
$("ben").addEventListener("mouseover", hienMeo); $("ben").addEventListener("mouseleave", anMeo);
$("ben").addEventListener("focusin", (e) => e.target.matches(":focus-visible") && hienMeo(e)); $("ben").addEventListener("focusout", anMeo);

khung.classList.add("khong-dong"); veBen(); requestAnimationFrame(() => requestAnimationFrame(() => khung.classList.remove("khong-dong")));      // lần mở trang đầu không chạy hiệu ứng
