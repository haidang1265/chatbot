"""Tạo bộ câu huấn luyện/kiểm tra ý định (y_dinh.csv) từ các mẫu câu viết tay.

Chạy:  python nlu/tao_y_dinh.py        -> ghi y_dinh.csv cạnh file này

Cách làm:
- Mỗi ý định có ~30 MẪU CÂU viết tay (có chỗ trống {mon}, {hk}, {khoa}, {nam}, {huong}); 12–16 mẫu gốc nằm ở MAU,
  phần bổ sung nằm ở them_mau.py (MAU_THEM) và được gộp vào MAU khi chạy.
- Mỗi mẫu sinh 4 biến thể: (1) bản chuẩn, (2) có từ đệm kiểu nói chuyện, (3) viết không dấu (sinh viên hay gõ vậy),
  (4) viết tắt kiểu nhắn tin (ko, đc, mk, vs, kì...).
- QUAN TRỌNG: chia train/test THEO MẪU (cả 3 biến thể của một mẫu luôn cùng tập). Nếu chia ngẫu nhiên theo câu,
  mô hình "thấy trước" cách diễn đạt trong tập kiểm tra và độ chính xác sẽ cao giả tạo.
"""
import csv
import random
import unicodedata
from pathlib import Path

from them_mau import MAU_THEM

SEED = 2026

MON = ["Giải tích 1", "giải tích 2", "xác suất thống kê", "XSTK", "Toán rời rạc", "cấu trúc dữ liệu", "CTDL", "kiến trúc máy tính",
       "mạng máy tính", "khoa học dữ liệu", "trí tuệ nhân tạo", "CSE3050", "lập trình nâng cao", "nhập môn lập trình",
       "vật lý 1", "đại số tuyến tính", "tiếng Anh B1", "triết học Mác Lênin", "học máy", "điện toán đám mây",
       "công nghệ phần mềm", "cơ sở dữ liệu", "hệ điều hành", "thiết kế luận lý số", "AET2014", "tư tưởng Hồ Chí Minh",
       "phát triển ứng dụng web", "an ninh thông tin", "thị giác máy tính", "kinh tế lượng"]
HUONG = ["AI", "trí tuệ nhân tạo", "SE", "kỹ thuật phần mềm", "IoT", "vi mạch", "fintech", "công nghệ tài chính"]
KHOA = ["2022", "2023", "2024", "2025"]
DEM_TRUOC = ["", "", "ê ", "bạn ơi ", "cho mình hỏi, ", "nhờ bạn: ", "à ", "này ", "xin hỏi ", "mình thắc mắc, "]
DEM_SAU = ["", "", " nhé", " giúp mình với", " đi", " ạ", " nha", " với"]

MAU = {
    "xa_giao": [
        "xin chào", "chào bạn", "hello", "hi bot", "chào buổi sáng", "alo có ai không", "bạn ơi", "chào, mình cần nhờ chút",
        "hế lô", "chào trợ lý", "mình muốn hỏi chút được không", "cảm ơn bạn", "ok cảm ơn nha", "tạm biệt nhé",
        "hôm nay bạn khỏe không", "cảm ơn, mình hiểu rồi",
    ],
    "goi_y_lo_trinh": [
        "kỳ này mình nên học những môn nào", "tư vấn giúp mình môn học kỳ này", "mình đang học kỳ {hk}, nên đăng ký môn gì",
        "gợi ý môn học cho sinh viên khóa {khoa}", "học kỳ tới mình nên học gì", "mình nên ưu tiên môn nào trước",
        "mình nên đăng ký những môn nào theo lộ trình", "bạn khuyên mình học gì kỳ này đi", "lộ trình học của mình kỳ này thế nào",
        "mình nên học môn nào để kịp tốt nghiệp", "mình đang chậm tiến độ, nên học gì để theo kịp",
        "kỳ {hk} mình cần học những môn bắt buộc nào", "cho mình danh sách môn nên học", "tư vấn đăng ký học phần giúp mình",
    ],
    "xep_thoi_khoa_bieu": [
        "xếp thời khóa biểu giúp mình", "lập lịch học kỳ này cho mình", "sắp xếp các môn không trùng lịch giúp mình",
        "mình muốn thời khóa biểu không bị trùng", "xếp lịch cho mình sao cho được nghỉ thứ 7",
        "làm thời khóa biểu cho mình với các môn vừa gợi ý", "mình muốn học buổi sáng, xếp giúp mình",
        "tạo thời khóa biểu cho mình đi", "xếp lớp cho {mon} và {mon} giúp mình", "giúp mình chọn lớp để không trùng giờ",
        "lên lịch học cả tuần giúp mình", "bạn xếp lịch giúp mình được không", "mình muốn dồn lịch học vào ít ngày nhất",
    ],
    "kiem_tra_lich": [
        "{mon} và {mon} có trùng lịch không", "mình chọn lớp {mon} nhóm 1 với {mon} nhóm 2 thì có bị trùng không",
        "kiểm tra giúp mình lịch này có trùng không", "hai lớp này học cùng giờ à", "mình đăng ký {mon} và {mon} cùng lúc được không",
        "check lịch giúp mình xem có bị đụng giờ không", "thời khóa biểu của mình có vấn đề gì không",
        "mình chọn mấy lớp này ổn chưa", "hai môn này có đụng tiết nhau không", "lựa chọn của mình có hợp lệ không",
        "{mon} với {mon} học cùng buổi hả", "xem giúp mình lịch có bị chồng nhau không",
    ],
    "hoi_lop_mo": [
        "{mon} kỳ này có mở lớp không", "môn {mon} học vào thứ mấy", "{mon} có những nhóm nào", "lớp {mon} còn chỗ không",
        "kỳ này {mon} có bao nhiêu lớp", "cho mình xem lịch học của {mon}", "{mon} học tiết mấy",
        "mình muốn đăng ký {mon}, có lớp nào còn slot không", "{mon} học ở phòng nào", "có lớp {mon} buổi sáng không",
        "{mon} mở những lớp nào", "tìm lớp {mon} giúp mình",
    ],
    "khai_bao_mon_da_dat": [
        "mình đã học xong {mon}", "mình qua môn {mon} rồi", "mình đã đạt {mon}", "{mon} mình học rồi",
        "mình hoàn thành {mon} và {mon} rồi", "mình pass {mon}", "em đã qua {mon}", "ghi nhận giúp mình là đã đạt {mon}",
        "mình học xong {mon} từ kỳ trước", "{mon} thì mình học xong rồi", "mình đã có {mon}", "cập nhật là mình đã qua {mon}",
    ],
    "khai_bao_mon_chua_dat": [
        "mình bị rớt {mon}", "mình trượt {mon}", "mình chưa qua môn {mon}", "{mon} mình chưa đạt", "mình phải học lại {mon}",
        "mình nợ môn {mon}", "mình thi lại {mon} chưa qua", "em rớt {mon} rồi", "ghi giúp mình là chưa đạt {mon}",
        "mình còn nợ {mon} với {mon}", "mình fail {mon}", "mình học {mon} nhưng không qua",
    ],
    "khai_bao_thong_tin": [
        "mình là sinh viên khóa {khoa}", "mình đang học kỳ {hk}", "mình học khóa {khoa}, kỳ {hk}", "em năm {nam} rồi",
        "mình theo hướng {huong}", "mình muốn chọn hướng {huong}", "mình sắp lên kỳ {hk}",
        "mình là sinh viên năm {nam} ngành khoa học máy tính", "mình thuộc khóa {khoa} đang học hướng {huong}",
        "kỳ này là kỳ {hk} của mình", "mình đang là năm {nam}, định hướng {huong}", "thông tin của mình: khóa {khoa}, học kỳ {hk}",
    ],
    "hoi_thong_tin_mon": [
        "{mon} mấy tín chỉ", "môn {mon} học ở kỳ mấy", "{mon} có bắt buộc không", "{mon} là môn gì", "{mon} thuộc khối nào",
        "học {mon} cần học trước môn nào", "môn {mon} có phải môn tự chọn không", "cho mình thông tin về môn {mon}",
        "{mon} bao nhiêu tín", "môn nào nên học trước {mon}", "{mon} thuộc hướng nào", "mã môn của {mon} là gì",
    ],
    "hoi_ly_do": [
        "tại sao bạn gợi ý môn này", "vì sao mình phải học lại {mon}", "lý do bạn xếp {mon} vào kỳ này là gì",
        "giải thích giúp mình vì sao lại chọn lớp đó", "sao lại bị trùng lịch", "tại sao {mon} không xếp được",
        "dựa vào đâu mà bạn gợi ý vậy", "vì sao lớp này bị báo đầy", "bạn căn cứ vào đâu để khuyên mình học môn này",
        "giải thích cho mình rõ hơn đi", "tại sao lại là {mon} mà không phải môn khác", "mình chưa hiểu vì sao lại gợi ý như vậy",
    ],
    "hoi_tu_chon": [
        "mình còn thiếu bao nhiêu tín chỉ tự chọn", "mình nên chọn môn tự chọn nào", "môn tự chọn nào hợp với hướng {huong}",
        "mình cần bao nhiêu tín chỉ tự chọn M5", "gợi ý môn tự chọn cho mình", "hướng {huong} học những môn gì",
        "nhóm tự chọn M2 gồm những môn nào", "mình cần đủ bao nhiêu tín chỉ tự chọn để tốt nghiệp",
        "môn cốt lõi của hướng {huong} là gì", "mình chưa biết chọn hướng nào, tư vấn giúp", "tự chọn kỳ này có những môn nào",
        "mình nên theo hướng nào",
    ],
    "sua_loi": [
        "không phải, ý mình là môn khác", "bạn hiểu sai ý mình rồi", "sai rồi", "không đúng", "ý mình không phải vậy",
        "mình muốn hỏi chuyện khác", "bạn hiểu nhầm rồi, mình hỏi về {mon}", "không phải {mon}, mình nói {mon} cơ",
        "nhầm rồi, mình nói kỳ {hk} chứ không phải kỳ khác", "thôi không phải cái đó",
        "ý mình là xếp lịch chứ không phải gợi ý môn", "bạn trả lời lạc đề rồi", "không phải thế, nghe mình nói lại nhé",
    ],
    "ngoai_pham_vi": [
        "hôm nay thời tiết thế nào", "đăng ký giúp mình luôn đi", "kể chuyện cười đi", "giá vàng hôm nay bao nhiêu",
        "học phí kỳ này là bao nhiêu", "điểm của mình là bao nhiêu", "cho mình số điện thoại phòng đào tạo",
        "giải giúp mình bài tập {mon}", "trường mình có câu lạc bộ nào", "trưa nay ăn gì", "viết giúp mình bài luận",
        "dịch giúp mình câu này sang tiếng Anh", "bao giờ có lịch thi", "đăng ký học phần trên hệ thống giúp mình",
    ],
}


# gộp mẫu bổ sung, bỏ mẫu trùng hệt
for _y, _ds in MAU_THEM.items():
    for _m in _ds:
        if _m not in MAU[_y]:
            MAU[_y].append(_m)

VIET_TAT = [("không", "ko"), ("được", "đc"), ("kỳ", "kì"), ("mình", "mk"), ("bạn", "b"), ("với", "vs"), ("giúp", "giúp"),
            ("những", "nhg"), ("học phần", "hp"), ("tín chỉ", "tc"), ("thời khóa biểu", "tkb"), ("sinh viên", "sv"),
            ("môn", "môn"), ("rồi", "r"), ("vậy", "z"), ("gì", "j")]


def viet_tat(s: str, rng: random.Random) -> str:
    """Giả lập kiểu nhắn tin: thay một số từ bằng dạng viết tắt, đôi khi bỏ luôn dấu."""
    for goc, tat in VIET_TAT:
        if goc in s and rng.random() < 0.7:
            s = s.replace(goc, tat)
    return bo_dau(s) if rng.random() < 0.4 else s


def bo_dau(s: str) -> str:
    s = unicodedata.normalize("NFD", s.replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def dien(mau: str, rng: random.Random) -> str:
    da_dung = []
    while "{mon}" in mau:  # các chỗ trống {mon} trong cùng một câu lấy môn khác nhau
        m = rng.choice([x for x in MON if x not in da_dung])
        da_dung.append(m)
        mau = mau.replace("{mon}", m, 1)
    return (mau.replace("{hk}", str(rng.randint(1, 8))).replace("{khoa}", rng.choice(KHOA))
            .replace("{nam}", str(rng.randint(1, 4))).replace("{huong}", rng.choice(HUONG)))


def tao():
    rng = random.Random(SEED)
    dong = []
    for y_dinh, ds_mau in MAU.items():
        # chia theo MẪU: khoảng 20% số mẫu của mỗi ý định vào tập kiểm tra
        chi_so = list(range(len(ds_mau)))
        rng.shuffle(chi_so)
        so_test = max(2, round(0.2 * len(ds_mau)))
        test = set(chi_so[:so_test])
        for i, mau in enumerate(ds_mau):
            tap = "test" if i in test else "train"
            nhom = f"{y_dinh}#{i}"
            ban_chuan = dien(mau, rng)
            co_dem = rng.choice(DEM_TRUOC) + dien(mau, rng) + rng.choice(DEM_SAU)
            khong_dau = bo_dau(dien(mau, rng))
            tat = viet_tat(dien(mau, rng), rng)
            for kieu, cau in (("chuan", ban_chuan), ("co_dem", co_dem), ("khong_dau", khong_dau), ("viet_tat", tat)):
                dong.append({"cau": cau.strip(), "y_dinh": y_dinh, "kieu": kieu, "nhom_mau": nhom, "tap": tap})
    # bỏ câu trùng hệt nhau trong cùng ý định (mẫu không có chỗ trống và không có từ đệm)
    thay, gap = [], set()
    for r in dong:
        khoa = (r["cau"].lower(), r["y_dinh"], r["tap"])
        if khoa not in gap:
            gap.add(khoa)
            thay.append(r)
    return thay


if __name__ == "__main__":
    ds = tao()
    out = Path(__file__).parent / "y_dinh.csv"
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["cau", "y_dinh", "kieu", "nhom_mau", "tap"])
        w.writeheader()
        w.writerows(ds)
    n_test = sum(r["tap"] == "test" for r in ds)
    print(f"{len(ds)} câu | train {len(ds) - n_test} | test {n_test} | {len(MAU)} ý định")
