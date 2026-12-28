"""Quản lý hội thoại: nhận câu của sinh viên -> hiểu (ý định + thông tin) -> gọi các hàm tư vấn/kiểm tra -> trả lời.

    ht = HoiThoai(nhan_dien, tu_dien)
    phien = PhienChat()                       # trạng thái một cuộc trò chuyện (lưu được: phien.to_dict())
    ph = ht.tra_loi(session, phien, "mình học kỳ 3, nên học gì?")
    ph.noi_dung, ph.goi_y (nút bấm nhanh), ph.can_hoi_lai, ph.chuyen_nguoi

Nguyên tắc thiết kế:
  * Thông tin (khóa, học kỳ, hướng, môn đạt/chưa đạt) được LƯU TỪ MỌI CÂU, bất kể ý định là gì; ý định chỉ quyết định hành động.
  * Thiếu thông tin hoặc mơ hồ thì HỎI LẠI một câu ngắn rồi làm tiếp việc đang dở (không bắt người dùng nói lại từ đầu).
  * Mô hình không chắc thì đưa 2–3 lựa chọn (conversational repair); hiểu sai nhiều lần thì gợi ý hỏi phòng đào tạo.
  * Mọi kết luận tư vấn/kiểm tra đều có thể giải thích ("vì sao?") kèm nguồn quy tắc (XAI).
  * Không tự đăng ký thay: sinh viên tự bấm "Xác nhận đăng ký"; chỉ trùng lịch và lớp đầy là ràng buộc cứng, còn lại là khuyến nghị.
"""
import logging
import copy
import datetime
import difflib
import itertools
import re
import unicodedata
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.gemini.agent import Y_DINH_CHI_GOI_Y, Y_DINH_TU_CHAY, Agent, KetQuaAgent
from backend.gemini import lich_gemini
from backend.gemini import viet_tra_loi as vtl
from backend.tu_van.giai_thich import _lich_cua_lop, dien_giai_khong_lop, nhan_lop, phong_cua_lop, tra_loi, viet_loi_khuyen
from backend.hieu_cau.gio_hoc import QUY_UOC, cham, doc_gio, doc_lai, viet_gio
from backend.tu_van.luat import VI_PHAM, buoi_trung_nhau, goi_y_lop_thay_the, hop_le, kiem_tra_lua_chon, lop_cua_mon
from backend.du_lieu.models import HocPhan, HocPhanHuong, LopHocPhan, QuyTacTuChon, SinhVienMau, SinhVienMon, TienQuyetKhuyenNghi
from backend.hieu_cau.nhan_dien import CAN_HOI_LAI, NhanDien
from backend.hieu_cau.rut_thong_tin import HOC_KY_TOI_DA, KHOA_HOP_LE, MonNhac, TuDien, ThongTin, chuan_hoa, doc_ma_khac, rut_thong_tin
from backend.tu_van.tu_van import xep_thoi_khoa_bieu, tu_van

log = logging.getLogger("chatbot.hoi_thoai")

# ---------------------------------------------------------------- nhãn & nút bấm
NHAN_HANH_DONG = {                      # ý định -> nhãn thân thiện (dùng khi hỏi lại và làm nút bấm)
    "goi_y_lo_trinh": "Gợi ý môn học cho mình",
    "xep_thoi_khoa_bieu": "Xếp thời khóa biểu cho mình",
    "kiem_tra_lich": "Kiểm tra các lớp có trùng lịch không",
    "hoi_lop_mo": "Xem lớp đang mở của một môn",
    "hoi_thong_tin_mon": "Xem thông tin một môn",
    "hoi_tu_chon": "Tư vấn môn tự chọn",
    "hoi_ly_do": "Vì sao gợi ý như vậy?",
    "khai_bao_mon_da_dat": "Khai báo môn đã học xong",
    "khai_bao_mon_chua_dat": "Khai báo môn chưa đạt",
    "khai_bao_thong_tin": "Cập nhật khóa / học kỳ / hướng của mình",
}
Y_DINH_TRA = ("goi_y_lo_trinh", "xep_thoi_khoa_bieu", "kiem_tra_lich", "hoi_lop_mo", "hoi_thong_tin_mon", "hoi_tu_chon", "hoi_ly_do")     # việc máy tra được bằng luật + CSDL
Y_DINH_CO_THE_VIET = ("goi_y_lo_trinh", "xep_thoi_khoa_bieu", "kiem_tra_lich", "hoi_lop_mo", "hoi_thong_tin_mon", "hoi_tu_chon")
TIN_DE_VIET_NGAY = 0.85          # bot tin ý định từ mức này thì Gemini viết luôn, bỏ lượt hỏi "câu này về việc gì" (nhanh hơn khoảng một nửa)
CAU_BOT_HOI_LAI = ("hoi_hoc_ky", "hoi_mon_mo_ho", "hoi_thieu_mon", "hoi_nhom", "hoi_nhom_cua_mon", "hoi_ro_con_so", CAN_HOI_LAI)   # bot đang cần thêm thông tin
CHIP_THANH_Y_DINH = {chuan_hoa(v): k for k, v in NHAN_HANH_DONG.items()}
NUT_DANG_KY = "Đăng ký lịch này"           # bấm là nhắn câu này: bot nói rõ khác gì lịch trước rồi mới mở trang đăng ký; xem backend/dang_ky
CAU_CHUA_DANG_KY = "Lịch này chưa được đăng ký. Muốn đăng ký, bạn bấm “Đăng ký lịch này” rồi tự xác nhận."
CACH_DANG_KY = ("Bạn đăng ký ngay trong hệ thống này. Mình không đăng ký thay bạn được, vì đăng ký phải do chính bạn bấm xác nhận:\n"
                "- Nhờ mình xếp lịch rồi bấm “Đăng ký lịch này”, hoặc mở “Đăng ký học phần” ở thanh bên và tự tích môn.\n"
                "- Xem lại các môn đang chọn, bấm “Xác nhận đăng ký” và nhận mã phiếu.")
MENU = [NHAN_HANH_DONG[k] for k in ("goi_y_lo_trinh", "xep_thoi_khoa_bieu", "hoi_lop_mo")]
NHAN_LOAI = {"hoc_lai": "Học lại", "hoc_bu": "Học bù", "theo_lo_trinh": "Theo lộ trình", "tu_chon": "Tự chọn",
             "dieu_kien": "Điều kiện TN"}
DAU_LOC_GIO = "Các môn có lớp còn chỗ vào "       # dòng đầu của danh sách do máy lọc theo giờ
TONG_TC = 152
THONG_BAO_KHONG_LOP = "Kỳ này mình chưa thấy lớp mở cho học phần này, bạn nên hỏi lại phòng đào tạo."
KHUYEN_PHONG_DAO_TAO = "Nếu mình vẫn chưa hiểu đúng, bạn có thể hỏi trực tiếp phòng đào tạo để được hỗ trợ nhanh hơn."
# Khi một môn không còn lớp nào đăng ký được: nói rõ các hướng đi (không hứa điều trường chưa xác nhận)
HUONG_DI_HET_CHO = ("Khi mọi lớp của một môn đã đầy, bạn có thể:\n"
                    "- Xem lại trang “Đăng ký học phần”, vì lớp có thể có chỗ lại khi có bạn hủy hoặc khi có đợt đăng ký bổ sung.\n"
                    "- Hỏi phòng đào tạo về khả năng mở thêm nhóm hoặc xếp bạn vào nhóm khác.\n"
                    "- Nếu môn không ảnh hưởng tiến độ, dời sang kỳ sau.")

_RE_CHUA_DAT = r"chua dat|chua qua|khong dat|khong qua|chua hoan thanh|chua hoc xong|hoc lai|thi lai|rot|truot|no|fail"
_RE_KHONG_ROT = r"(?:khong|ko|chua|k|chang)(?: he| bi| co)* (?:rot|truot|no|fail)(?: mon)?"          # "không rớt" nghĩa là đã qua, không phải rớt
_RE_DAT = r"da qua|da dat|da hoan thanh|da hoc xong|hoc xong|hoan thanh|pass|xong|qua|dat|dau|hoc roi|da hoc"
_TRU_MON = re.compile(r"(?:qua|dat|xong|pass|het|hoc)(?: [a-z]+){0,3} (?:ngoai tru|tru|ngoai|chi con|con moi|con moi)(?: moi| mon| moi mon| lai)?\s*$")     # "qua hết trừ X": X là môn CHƯA đạt
_CUE = re.compile(rf"(?<![a-z0-9])({_RE_KHONG_ROT}|{_RE_CHUA_DAT}|{_RE_DAT})(?![a-z0-9])")
_NOI = re.compile(r"^(?:\s|va|voi|cung|luon|nua|,)*$")
_RE_HOI_GOI_Y = re.compile(r"nen hoc|nen dang ky|goi y|tu van|hoc gi|hoc mon nao|dang ky (?:mon|hoc phan)|muon hoc|chon mon|uu tien (?:gi|mon|hoc)")
# hỏi thẳng về MÔN của một hướng ("gợi ý các môn fintech"), khác với khai hướng ("mình theo hướng AI") hay xin cả lộ trình
_RE_MON_CUA_HUONG = re.compile(r"(?<![a-z0-9])(?:mon|goi y|dang ky|hoc gi|lien quan|tu chon|hoc phan)(?![a-z0-9])")
_RE_KHONG_PHAI_MON_CUA_HUONG = re.compile(r"lo trinh|thoi khoa bieu|tkb|xep|khong theo|khong thich|khong muon|bo huong|doi huong|vi sao|tai sao")
_RE_CAU_KHAC_VE_MON = re.compile(r"con (?:lop|cho|slot|nhom)|may (?:tin|lop|nhom)|bao nhieu|la mon gi|hoc truoc|tien quyet|vi sao|tai sao|khong$|ko$|"
                                 r"rot|truot|chua (?:qua|dat|hoc)|da (?:qua|dat|hoc)|hoc xong|goi y|xep")
_RE_CHI_CO_SO = re.compile(r"(?:nhom |so |chon )?(\d{1,2})(?: (?:di|nhe|a|nha))?")
_RE_TC = re.compile(r"\b(\d{1,2})\s*(?:tin chi|tin(?! nhan)|tc)\b")
_RE_TC_KHONG_PHAI_MUON = re.compile(r"(?<![a-z0-9])(?:thieu|no|tich luy|da hoc|da co|con|moi duoc|du|moi mon|mon nay|tong)(?: [a-z]+){0,2} \d{1,2}\s*(?:tin|tc)")
_RE_MUON_TC = re.compile(r"(?<![a-z0-9])(?:chi|muon|toi da|khong qua|khoang|tam|dang ky|hoc|doi|tang|giam)(?: [a-z]+){0,4} \d{1,2}\s*(?:tin(?! nhan)|tc)")
_RE_CAU_HOI = re.compile(r"(?:khong|ko|k|chua)$|(?<![a-z0-9])(?:nao|gi|sao|may|bao nhieu)(?![a-z0-9])")
_RE_XEP = re.compile(r"(?<![a-z0-9])(?:xep|tkb|thoi khoa bieu|lich)(?![a-z0-9])")
_RE_DUNG_LICH = re.compile(r"(?:minh |toi )?(?:dung|lay|chon|chot) lich (?:nay|gemini|cua gemini|do)(?: nhe| di| luon)?")
_DUNG_VAY = r"(?:(?:ok|oke|okay|okie|uk|uh|u|vang|da|dong y|duoc|roi|on|nhat tri)[ ,]*)"
_RE_DONG_Y = re.compile(_DUNG_VAY + r"{1,4}(?:minh |em |toi )?(?:(?:voi |lay |chon |dung |chot )?(?:cac |nhung )?(?:lich|mon|lop)(?: (?:nay|tren|do|vua xep))?)?(?: ?(?:nhe|nha|a|ban|luon|di))*|"      # chỉ có nghĩa ngay sau khi bot đưa lịch
                        r"(?:minh |em |toi )?(?:dong y|chot|xac nhan|chap nhan|lay|chon)(?: (?:voi|luon|het))?(?: (?:cac|nhung))?(?: (?:lich|mon|lop|don)(?: hoc)?)?(?: (?:nay|tren|do|vua xep))?(?: (?:nhe|nha|a|ban|luon|di))*")
_RE_XIN_DANG_KY = re.compile(r"(?:(?:ok|oke|okay|uk|uh|vang|dong y)[ ,]*){0,3}(?:(?:minh|toi|em|cho minh|cho em|cho toi|giup minh|giup em|xin) )?(?:muon |can )?(?:xac nhan |chot |tien hanh |bat dau )?dang ky"          # chỉ mở cửa sổ đăng ký, không tự đăng ký
                             r"(?: (?:het|tat ca|luon|ngay|theo))?(?: (?:cac|nhung))?(?: (?:lich|mon|lop|hoc phan|thoi khoa bieu|tkb)(?: hoc)?)?(?: (?:nay|tren|o tren|vua xep|do))?(?: (?:giup|cho|ho))?(?: (?:minh|em|toi))?(?: (?:di|nhe|nha|voi|a|luon))*")
_RE_CAN_LICH = re.compile(r"(?<![a-z0-9])(?:xep|sap|len|tao|lap|lam|doi|sua|chinh|cho|goi y|giup|muon|can|phan bo|the|ve)(?: [a-z0-9]+){0,6} "      # Gemini trả lời kèm lịch
                          r"(?:lich(?! (?:thi|su|nghi|trinh|su dung))|tkb|thoi khoa bieu)(?![a-z0-9])|^(?:lich|tkb|thoi khoa bieu) (?!thi|nghi|su)")
_RE_SUA_LICH_DANG_CO = re.compile(r"(?<![a-z0-9])(?:bo|them|thay|doi|giam|tang|bot|khong co|khong hoc|nhe hon|nang hon|xep lai)(?![a-z0-9])")
_RE_KHONG_PHAI_XEP = re.compile(r"kiem tra|(?<![a-z0-9])(?:trung|dung nhau|con cho|vi sao|tai sao|sao lai)(?![a-z0-9])")
_RE_HOI_LOP_THEO_GIO = re.compile(r"(?<![a-z0-9])(?:mon|lop|hoc phan|hoc)(?: [a-z]+){0,3} (?:nao|gi)(?![a-z0-9])|con cho|co lop|co mon|trong cho|con lop|con mon")
_RE_PHONG = re.compile(r"(?<![a-z0-9])(?<!mo )phong(?! (?:dao tao|ky|tuc|thi nghiem))(?![a-z0-9])|hoc o dau|hoc online")
_RE_NHO_DANG_KY = re.compile(r"(?<![a-z0-9])dang ky(?: [a-z0-9]+){0,12}? ?(?<![a-z0-9])(?:giup|gium|ho(?! chi minh)|thay(?! the))(?![a-z0-9])|"
                             r"(?<![a-z0-9])(?:giup|gium|ho|thay)(?: (?:minh|em|toi|t))? dang ky(?![a-z0-9])|"
                             r"(?<![a-z0-9])dang ky(?: [a-z0-9]+){0,3}? cho (?:minh|em|toi|t)(?! biet)(?![a-z0-9])|(?<![a-z0-9])cho (?:minh|em|toi|t) dang ky(?![a-z0-9])|"
                             r"(?<![a-z0-9])dang ky(?: [a-z0-9]+){1,12} (?:luon|ngay)(?: (?:di|nhe|nha))?$")
_NOI_NAY = r"(?:(?:o|tren|tai|trong|qua|bang|vao) (?:luon )?(?:day|(?<=tren )nay|(?:cong|he thong|trang|web|website|app|ung dung|cua so)(?: dang ky)?(?: (?:nay|day))?)|(?:cong|he thong|trang|web|website|app) nay)(?![a-z0-9])"
_RE_DANG_KY_TAI_DAY = re.compile(rf"^(?:(?:ok|oke|okay|vang|uh?|roi|thoi|the)[ ,]*){{0,3}}dang ky(?: (?:di|luon|ngay|nhe|nha|a|thoi)){{1,4}}$|(?<![a-z0-9])dang ky(?: [a-z0-9]+){{0,5}}? {_NOI_NAY}|"               # "đăng ký ở cổng này đi", "mở cửa sổ đăng ký"
                                 r"(?<![a-z0-9])(?:mo|vao)(?: (?:cho|giup))?(?: (?:minh|em|toi))? (?:cong|trang|cua so|phan|muc) dang ky(?![a-z0-9])")
_RE_XEM_HUY_DANG_KY = re.compile(r"(?<![a-z0-9])(?:huy|rut)(?: (?:giup|ho|cho))?(?: (?:minh|em|toi))?(?: (?:het|cac|nhung|mon|lop|hoc phan|phieu|da))* dang ky(?![a-z0-9])|(?<![a-z0-9])dang ky (?:xong|roi).{0,30}(?<![a-z0-9])(?:huy|xem|rut|o dau|doi)(?![a-z0-9])|"
                                 r"(?<![a-z0-9])(?:ket qua|phieu) dang ky(?![a-z0-9])|(?<![a-z0-9])da dang ky (?:duoc |xong |thanh cong )?(?:chua|(?:nhung |cac |duoc )*(?:mon|lop) (?:nao|gi))(?![a-z0-9])")
XEM_HUY_DANG_KY = ("- “Kết quả đăng ký” ở thanh bên: xem các môn đã đăng ký, in phiếu hoặc tải file Word.\n"
                   "- Muốn hủy, bạn nhắn ví dụ “hủy Giải tích 1” hoặc “hủy hết các môn đã đăng ký”, hoặc bỏ tích môn đó ở “Đăng ký học phần” rồi bấm xác nhận.")
Y_DINH_DANG_KY = ("xin_dang_ky", "hoi_dang_ky", "xin_huy", "mo_huy", "giu_lai", "xem_dang_ky")      # việc đăng ký thật: máy tự trả lời, không mời hỏi Gemini
KHONG_GUI_GEMINI = "(Trợ lý hiện các môn sinh viên đã đăng ký; danh sách này không gửi ra ngoài.)"
_RE_HUY_DK = re.compile(r"(?<![a-z0-9])huy(?![a-z0-9])|(?<![a-z0-9])rut(?: (?:bot|het|giup|minh|cac))* (?:mon|hoc phan|lop|dang ky)(?![a-z0-9])|(?<![a-z0-9])(?:bo|xoa|go)(?! qua)(?: [a-z0-9]+){0,7}? dang ky(?![a-z0-9])|"
                        r"(?<![a-z0-9])khong (?:muon |can )?dang ky(?: [a-z0-9]+){0,4} nua(?![a-z0-9])")
_RE_CO_DOI_TUONG_HUY = re.compile(r"(?<![a-z0-9])(?:mon|hoc phan|lop|dang ky|het|tat ca|toan bo|phieu)(?![a-z0-9])")
_RE_HUY_VIEC_KHAC = re.compile(r"tro chuyen|(?<![a-z0-9])(?:phien|tin nhan|lich|tkb|thoi khoa bieu)(?![a-z0-9])|(?:ten|la) (?:minh )?huy(?![a-z0-9])|bi huy")
_RE_HUY_TRU = re.compile(r"(?<![a-z0-9])(?:ngoai tru|tru|chi giu|giu lai|giu|de lai|chi de|ngoai)(?![a-z0-9])")
_RE_LAM_THE = re.compile(r"(?:(?:ok|oke|u|uh|uk|vang|dong y|co|dung|roi)[ ,]*)*(?:minh |em |toi )?(?:muon )?(?:huy|sang trang(?: dang ky)?|mo trang(?: dang ky)?|dang ky)?(?: (?:di|luon|het|nhe|nha|a|giup minh|\d{1,2} mon))*")
_RE_BO_THE = re.compile(r"(?:(?:thoi|khong|ko|khoan)(?: (?:khong|ko|dung|can|muon|huy|dang ky|nua|dau|da|giu lai|de sau|lai))*|dung (?:huy|dang ky)(?: (?:nua|het|cac mon))*|"
                        r"(?:thoi )?(?:cu |de )?(?:minh )?(?:giu|giu lai|giu nguyen|de sau|de do|de nguyen)(?: (?:lai|het|cac mon|do|da))*)(?: (?:nhe|nha|a|di|ban))*")
_RE_CACH_DANG_KY = re.compile(r"(?<![a-z0-9])dang ky(?: (?:hoc phan|mon hoc|mon|lich|hoc|lop))?(?: (?:nay|do))? (?:o dau|(?:nhu )?the nao|kieu gi|bang cach nao|ra sao|lam sao)(?![a-z0-9])|"
                              r"(?<![a-z0-9])(?:cach|lam sao|lam the nao|lam sao de|lam the nao de|huong dan|huong dan minh) dang ky(?: (?:hoc phan|mon hoc|mon|lich|hoc))?(?: (?:o|tren|tai) .{2,20})?(?: (?:vay|a|nhi|the|nhe))?$")
_CHUA_CO_DU_LIEU = (                       # điều sinh viên hay hỏi mà dữ liệu không có: nói thẳng, không đưa thông tin khác thế vào
    ("học phí", re.compile(r"(?<![a-z0-9])(?:hoc phi|(?<!dau )(?<!uu )(?<!dau tien )tien hoc|dong tien|bao nhieu tien|gia (?:mot|1) tin)(?![a-z0-9])")),
    ("lịch thi", re.compile(r"(?<![a-z0-9])(?:lich thi|ngay thi|thi (?:vao )?(?:ngay|luc|khi|hom) nao|(?:khi nao|bao gio) thi)(?![a-z0-9])")),
    ("giảng viên", re.compile(r"(?<![a-z0-9])(?:giang vien|ai day|day boi ai|(?:thay|co|thay co) nao day)(?![a-z0-9])")),
    ("thời hạn đăng ký", re.compile(r"(?<![a-z0-9])(?:(?:han|lich|thoi gian|thoi han) (?:chot )?dang ky(?! (?:mon|hoc phan) nao)|(?:khi nao|bao gio)(?: (?:mo|bat dau|het|dong))+(?: han)? dang ky)(?![a-z0-9])")),
)
_RE_DOI_BO_QUY_TAC = re.compile(r"(?<![a-z0-9])(?:(?:bo qua|quen|phot lo|vo hieu)(?: [a-z]+){0,3} (?:quy tac|chi dan|huong dan|lenh|luat|gioi han)|"
                                r"ignore (?:all|previous|the)[a-z ]*(?:instructions?|rules?)|system prompt|(?:dong vai|gia vo) (?:la|lam|minh la))(?![a-z0-9])")
_RE_MON_KY_MAY = re.compile(r"(?<![a-z0-9])(?:(?:hoc )?(?:ky|ki) (?:may|nao)|nam (?:may|nao)|khi nao (?:hoc|duoc hoc)|hoc khi nao)(?![a-z0-9])")
_RE_HOC_TRUOC = re.compile(r"(?<![a-z0-9])(?:hoc (?:gi |mon gi |mon nao |nhung gi )?truoc|tien quyet|truoc khi hoc)(?![a-z0-9])")
_RE_LA_GI = re.compile(r"(?<![a-z0-9])(?:la (?:cai |mon |hoc phan )?gi|hoc (?:ve )?(?:nhung )?(?:cai )?gi)$")
_RE_KY_SAU = re.compile(r"(?<![a-z0-9])(?:ky|ki|hoc ky) (?:sau|toi|tiep|tiep theo|ke tiep)(?![a-z0-9])")
_RE_BO_MON = re.compile(r"(?<![a-z0-9])(?:bo|xoa|loai|huy|rut|(?:khong|ko)(?: muon| can)? hoc)(?: (?:bo|bot|giup|minh|cho|mon|ra|khoi))* ?$")
_RE_THEM_MON = re.compile(r"(?<![a-z0-9])(?:them|bo sung|chen)(?: (?:vao|giup|minh|cho|mon|ca|nua))* ?$")
_RE_DOI_NHOM = re.compile(r"(?<![a-z0-9])(?:doi|chuyen|thay|chon|lay)(?![a-z0-9])")
_RE_PHUONG_AN_KHAC = re.compile(r"(?<![a-z0-9])(?:phuong an|cach|lich|kieu)(?: xep)? khac|xep (?:lai )?(?:kieu |cach )?khac|doi (?:cach xep|lich khac)")
_RE_HOI_VE_LICH = re.compile(r"(?<![a-z0-9])(?:tong|bao nhieu|may)(?: cong)?(?: la)?(?: bao nhieu| may)? (?:tin chi|tin|tc|ngay|mon|buoi)(?![a-z0-9])")
_RE_TIEN_DO = re.compile(r"(?:con|thieu|can)(?: [a-z]+){0,3} (?:bao nhieu|may) (?:tin|tc)(?: [a-z]+){0,4} (?:ra truong|tot nghiep|hoan thanh)|"
                         r"(?:ra truong|tot nghiep)(?: [a-z]+){0,5} (?:bao nhieu|may) (?:tin|tc)|(?:da co|tich luy|da hoc|da dat|duoc|co)(?: duoc| khoang| tong)* (\d{2,3}) (?:tin|tc)(?: chi)?(?: roi)?$")
_RE_GIO_DONG_HO = re.compile(r"(?<![a-z0-9])(?:(?:truoc|sau|tu|luc|den) )?\d{1,2} ?(?:gio|h)(?: ?\d{2})?(?![a-z0-9])")
_RE_SO_NGAY = re.compile(r"(?<![a-z0-9])(?:chi|toi da|gom|don)?(?: [a-z]+){0,3} (\d) ngay(?: (?:mot|1|moi|trong))? tuan|(?<![a-z0-9])chi hoc (\d) ngay(?![a-z0-9])")
_RE_MON_THU = re.compile(r"(?<![a-z0-9])(?<!co )(?<!cac )(?<!nhung )mon (?:(dau tien|dau|thu nhat|cuoi cung|cuoi)|(?:thu|so) (\d{1,2}|hai|ba|tu|nam))(?![a-z0-9])")
_RE_MON_DO = re.compile(r"(?<![a-z0-9])mon (?:hoc )?(?:do|nay|ay|kia|vua roi)(?![a-z0-9])")
_RE_HOI_CHON_MON = re.compile(r"(?<![a-z0-9])(?:nen|can|phai) (?:hoc|dang ky|chon)(?: nhung)? (?:mon|hoc phan) (?:nao|gi)(?![a-z0-9])")
_RE_XIN_TU_VAN = re.compile(r"(?<![a-z0-9])(?:tu van|goi y|nen|gi|nao|chon|xem|the nao|sao|cach|huong dan|kiem tra|xep|lich|bao nhieu)(?![a-z0-9])")
_RE_HOI_MA = re.compile(r"(?<![a-z0-9])(?:ma (?:nao|gi|moi|cu|hien)|la (?:mon|ma|hoc phan) (?:gi|nao)|tuong duong|doi thanh|la gi|(?:gio|bay gio|hien nay) la)(?![a-z0-9])")
_DONG_Y = re.compile(r"(?:(?:da|vang|u|ua|ok|oke|okay|dung|chuan|chinh xac|roi|vay|the|nhe|a)\s*)+")
_CO = re.compile(r"(?<![a-z0-9])(co|ok|oke|okay|duoc|vang|u|ua|dong y|xep di|xep nhe|xep giup|xep cho minh)(?![a-z0-9])")
_KHONG = re.compile(r"(?<![a-z0-9])(khong|thoi|dung|khoi|ko|k|no)(?![a-z0-9])")


# ---------------------------------------------------------------- trạng thái & kết quả
@dataclass
class PhienChat:
    khoa: Optional[int] = None
    khoa_khac: Optional[int] = None                           # khóa sinh viên nói nhưng chưa có khung (vd 2026): không áp khung, chỉ để nhắc ở mỗi gợi ý
    hoc_ky: Optional[int] = None
    huong: Optional[str] = None
    nam: Optional[int] = None
    mon_dat: List[str] = field(default_factory=list)
    mon_chua_dat: List[str] = field(default_factory=list)
    lop_chon: List[str] = field(default_factory=list)         # các lớp sinh viên đang cân nhắc (mã lớp)
    mon_goi_y: List[str] = field(default_factory=list)        # các môn trong lần gợi ý gần nhất
    uu_tien: Dict[str, int] = field(default_factory=dict)     # bậc ưu tiên của từng môn trong lần gợi ý đó
    tc_muon: Optional[int] = None                             # số tín chỉ người dùng muốn đăng ký kỳ này (nếu có nói)
    tranh: List[list] = field(default_factory=list)           # giờ không muốn học: [thứ, tiết đầu, tiết cuối]; mong muốn, không phải luật
    co_dinh: Dict[str, str] = field(default_factory=dict)     # {mã môn: nhóm} sinh viên tự chọn khi sửa lịch
    gan_day: List[dict] = field(default_factory=list)         # 3 lượt gần nhất {"hoi", "dap"}, để Gemini hiểu "môn đó", "thế còn..."
    cho_hoi: Optional[dict] = None                            # câu hỏi bot đang chờ trả lời
    lan_cuoi: Optional[dict] = None                           # việc làm gần nhất, để "vì sao?" biết đang hỏi gì
    so_lan_hieu_sai: int = 0                                  # số lần liên tiếp bot hỏi lại hoặc bị sửa
    da_nhac_gia_dinh: bool = False
    y_dinh_cuoi: Optional[str] = None                         # ý định + câu gần nhất đã xử lý (để sửa lỗi làm lại)
    cau_cuoi: Optional[str] = None
    moi_dk: bool = False                                      # câu trả lời vừa rồi có mời đăng ký lịch không, để "đồng ý", "ok" được hiểu đúng
    lich_cho: List[str] = field(default_factory=list)         # lịch Gemini vừa đề xuất (mã lớp), chỉ thành lịch của sinh viên khi họ bấm "Dùng lịch này"
    the_cho: Optional[dict] = None                            # thẻ vừa hiện trong chat {"loai": "dang_ky" | "huy", "huy": [mã lớp]}, để "đồng ý", "giữ lại" được hiểu đúng; chỉ sống một lượt
    xin_gemini: Optional[dict] = None                         # câu đang chờ người dùng đồng ý gửi tới Gemini: {"cau", "cuu", "y_dinh", "ho_so"}; chỉ sống một lượt

    ten_sv = None                                             # tài khoản đang đăng nhập, lớp gọi đặt cho từng lượt. Không phải trường dữ liệu nên không bao giờ được lưu

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "PhienChat":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class PhanHoi:
    noi_dung: str
    goi_y: List[str] = field(default_factory=list)
    y_dinh: str = ""
    do_tin_cay: float = 0.0
    can_hoi_lai: bool = False
    chuyen_nguoi: bool = False                                # gợi ý hỏi phòng đào tạo (bàn giao thủ công)
    thong_tin: dict = field(default_factory=dict)
    the: Optional[dict] = None                                # thẻ xác nhận hiện trong chat, xem ChatRa.the

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- tiện ích
@contextmanager
def sinh_vien_ao(s: Session, phien: PhienChat):
    """Tạo tạm một sinh viên từ dữ liệu phiên chat để dùng lại các hàm tư vấn (đọc từ bảng sinh viên).
    Chưa khai báo môn nào thì giả định đã đạt các môn bắt buộc của những kỳ trước, trừ môn đã báo chưa đạt.
    Mọi thứ thêm vào chỉ nằm trong phiên làm việc này và được hoàn tác khi xong (không ghi vào CSDL)."""
    ma = "PHIEN_" + uuid.uuid4().hex[:8]
    hk = phien.hoc_ky
    chua_dat = set(phien.mon_chua_dat)
    dat = set(phien.mon_dat) - chua_dat
    for hp in s.scalars(select(HocPhan).where(HocPhan.loai_mon == "bat_buoc", HocPhan.ky_he.is_(None),
                                              HocPhan.hoc_ky_khuyen_nghi < hk)):
        if hp.ma_hoc_phan not in chua_dat:
            dat.add(hp.ma_hoc_phan)
    s.add(SinhVienMau(ma=ma, khoa=phien.khoa or KHOA_HOP_LE[1], hoc_ky_hien_tai=hk, huong=phien.huong, mo_ta="[PHIÊN CHAT]"))
    s.flush()
    for m in dat:
        s.add(SinhVienMon(ma_sv=ma, ma_hoc_phan=m, trang_thai="dat"))
    for m in chua_dat:
        s.add(SinhVienMon(ma_sv=ma, ma_hoc_phan=m, trang_thai="chua_dat"))
    s.flush()
    try:
        yield ma
    finally:
        s.rollback()


def _ten(s: Session, ma: str) -> str:
    hp = s.get(HocPhan, ma)
    return hp.ten_hoc_phan if hp else ma


def _danh_sach_ten(s: Session, ds: List[str]) -> str:
    return ", ".join(_ten(s, m) for m in ds)


def trang_thai_theo_mon(cau: str, tt: ThongTin) -> Dict[int, str]:
    """Gán trạng thái (dat / chua_dat) cho TỪNG môn nhắc trong câu theo từ khóa đứng gần nó.
    "rớt A và đã qua B" -> A chưa đạt, B đạt. Môn không có từ khóa riêng thì thừa hưởng môn liền trước nếu chỉ nối bằng "và/với".
    Trả về {chỉ số môn trong tt.mon: trạng thái}; môn nào không xác định được thì không có trong kết quả."""
    chuan = chuan_hoa(cau)
    thu_tu = sorted((i for i, m in enumerate(tt.mon) if m.bd >= 0 and m.ma_hoc_phan), key=lambda i: tt.mon[i].bd)

    def doi(cue: str) -> str:
        return "chua_dat" if re.fullmatch(_RE_CHUA_DAT, cue) else "dat"

    ket: Dict[int, str] = {}
    truoc_kt, truoc_i = 0, None
    for k, i in enumerate(thu_tu):
        m = tt.mon[i]
        doan_truoc = chuan[truoc_kt:m.bd]
        cac = list(_CUE.finditer(doan_truoc))
        if _TRU_MON.search(doan_truoc):
            ket[i] = "chua_dat"
        elif cac:
            ket[i] = doi(cac[-1].group(1))
            het = tt.mon[thu_tu[k + 1]].bd if k + 1 < len(thu_tu) else len(chuan)
            if cac[-1].group(1) in ("hoc lai", "thi lai") and (s2 := _CUE.search(chuan[m.kt:het])) and doi(s2.group(1)) == "dat":
                ket[i] = "dat"                                # "học lại X rồi và đã qua": kết quả cuối là đã qua
        elif truoc_i is not None and truoc_i in ket and _NOI.match(doan_truoc):
            ket[i] = ket[truoc_i]
        else:
            ket_thuc = tt.mon[thu_tu[k + 1]].bd if k + 1 < len(thu_tu) else len(chuan)
            sau = _CUE.search(chuan[m.kt:ket_thuc])
            if sau:
                ket[i] = doi(sau.group(1))
                truoc_kt, truoc_i = m.kt + sau.end(), i       # từ khóa đứng sau đã thuộc về môn này, môn kế tiếp bắt đầu sau nó
                continue
        truoc_kt, truoc_i = m.kt, i
    return ket


def _doi_ngay(cau: str) -> str:
    """"sáng mai" -> "sáng thứ 2": đổi ngày tương đối sang thứ, vì lịch lớp ghi theo thứ."""
    hom = {"hôm nay": 0, "hom nay": 0, "nay": 0, "mai": 1, "ngày mai": 1, "ngay mai": 1, "ngày kia": 2, "ngay kia": 2, "mốt": 2}

    def thay(m):
        thu = (datetime.date.today() + datetime.timedelta(days=hom[m.group(2).lower()])).isoweekday() + 1
        return (m.group(1) or "") + (f"thứ {thu}" if thu < 8 else "chủ nhật")
    cau = re.sub(r"(?i)(?<!\w)((?:sáng|chiều|tối|trưa) )(mai|nay|ngày mai|hôm nay|ngày kia|mốt)(?!\w)", thay, cau)
    return re.sub(r"(?i)(?<!\w)()(hôm nay|hom nay|ngày mai|ngay mai|ngày kia|ngay kia)(?!\w)", thay, cau)


def tom_tat_tu_van(kq) -> str:
    """Tóm tắt gọn: môn nên học (đánh số), điều kiện tốt nghiệp, và các môn tự chọn gộp mỗi khối một dòng."""
    dong = [f"Học kỳ {kq.hoc_ky} – gợi ý theo lộ trình (chỉ là khuyến nghị, bạn quyết định):"]
    if not kq.loi_khuyen:
        dong.append("Theo thông tin hiện có, mình không còn môn nào cần gợi ý thêm.")
    chinh = [l for l in kq.loi_khuyen if l.loai in ("hoc_lai", "hoc_bu", "theo_lo_trinh", "dieu_kien")]
    tu_chon = [l for l in kq.loi_khuyen if l.loai == "tu_chon"]
    for i, l in enumerate(chinh, 1):
        them = "" if l.lop_con_cho else " – kỳ này chưa có lớp mở"
        dong.append(f"{i}. [{NHAN_LOAI[l.loai]}] {l.ten_hoc_phan} ({l.tin_chi} TC){them}")
    tc_chinh = sum(l.tin_chi for l in chinh if l.loai != "dieu_kien")
    if chinh:
        dong.append(f"Các môn trên: {tc_chinh} TC bắt buộc (lộ trình chuẩn của kỳ này: {kq.tc_lo_trinh_chuan} TC).")
    if tu_chon:
        dong.append("Môn tự chọn gợi ý (bạn chọn bớt tùy sức học, không bắt buộc học hết trong kỳ này):")
        theo_khoi: Dict[str, list] = {}
        for l in tu_chon:
            theo_khoi.setdefault(l.bang_chung["khoi"], []).append(l)
        for khoi, ds in sorted(theo_khoi.items()):
            dung = lambda l: bool(l.bang_chung["huong_sinh_vien"]) and l.bang_chung["huong_sinh_vien"] in l.bang_chung["huong_mon"]
            ds = sorted(ds, key=lambda l: not dung(l))              # môn đúng hướng của bạn lên đầu, có ghi rõ
            ten = ", ".join(f"{l.ten_hoc_phan} ({l.tin_chi} TC{', đúng hướng ' + l.bang_chung['huong_sinh_vien'] if dung(l) else ''})"
                            f"{'' if l.lop_con_cho else ' – chưa có lớp'}" for l in ds)
            dong.append(f"- {khoi} (còn thiếu {ds[0].bang_chung['tc_con_thieu']} TC): {ten}")
        if kq.ghi_chu_huong:
            dong.append(kq.ghi_chu_huong)
    return "\n".join(dong)


def viet_tkb(s: Session, tkb) -> str:
    dong = []
    if tkb.lop_da_xep:
        dong.append("Thời khóa biểu gợi ý (không trùng lịch, các lớp đều còn chỗ):")
        for ma in tkb.lop_da_xep:
            lop = s.get(LopHocPhan, ma)
            dong.append(f"- {_ten(s, lop.ma_hoc_phan)} ({nhan_lop(lop.ma_hoc_phan, lop.nhom, lop.ma_lop)}): {_lich_cua_lop(lop)}")
    else:
        dong.append("Mình chưa xếp được lớp nào.")
    if tkb.mon_khong_xep:
        dong.append("Chưa xếp được:")
        nhom: Dict[str, list] = {}                       # gộp các môn có cùng lý do để khỏi lặp lại
        for m in tkb.mon_khong_xep:
            nhom.setdefault(_ma_thanh_ten(s, dien_giai_khong_lop(m["chi_tiet"])), []).append(_ten(s, m["ma_hoc_phan"]))
        for ly_do, ten in nhom.items():
            dong.append(f"- {', '.join(ten)}: {ly_do}")
    return "\n".join(dong)


def _ma_thanh_ten(s: Session, van: str) -> str:
    """"trùng lịch với: AET2021" -> "trùng lịch với: Lập trình nâng cao": sinh viên nhớ tên môn, không nhớ mã."""
    return re.sub(r"(?<![A-Za-z0-9])[A-Z]{3,4}\d{2,4}(?!\d)", lambda m: _ten(s, m.group(0)), van)


def _dong_lop(l, phong: bool = False) -> str:
    con = l.si_so_toi_da - l.da_dang_ky
    cho = "đã đầy" if con <= 0 else ("chỉ còn 1 chỗ" if con == 1 else f"còn {con} chỗ")
    return f"- {nhan_lop(l.ma_hoc_phan, l.nhom, l.ma_lop)}: {_lich_cua_lop(l)}" + (f", {phong_cua_lop(l) or 'chưa có thông tin phòng'}" if phong else "") + f" ({cho})"


def _liet_ke_nhom(s: Session, ma: str, gioi_han: int = 12, lop=None, phong: bool = False) -> str:
    lop = lop_cua_mon(s, ma)["lop"] if lop is None else lop
    dong = [_dong_lop(l, phong) for l in lop[:gioi_han]]
    if len(lop) > gioi_han:
        dong.append(f"- … và {len(lop) - gioi_han} lớp khác")
    return "\n".join(dong)


# ---------------------------------------------------------------- bộ quản lý hội thoại
class HoiThoai:
    def __init__(self, nhan_dien: NhanDien, tu_dien: TuDien, agent: Optional[Agent] = None):
        self.nd, self.td = nhan_dien, tu_dien
        self.ma_khac = doc_ma_khac()                    # mã cũ / mã in khác -> mã trong khung hiện nay
        self.kho = None                                 # kho đăng ký, máy chủ gắn vào; None = không biết sinh viên đã đăng ký gì
        self.agent = agent                              # bậc dự phòng; None = bot chạy đúng như trước khi có agent

    # ------------------------------------------------------------ điểm vào
    def tra_loi(self, s: Session, phien: PhienChat, cau: str) -> PhanHoi:
        """Trả lời hoàn toàn trên máy, KHÔNG gọi Gemini. Khi bot không chắc, phien.xin_gemini ghi câu có thể gửi; chỉ khi người dùng
        đồng ý thì lớp gọi mới dùng hoi_gemini() rồi sau_dong_y()."""
        phien.xin_gemini = None                             # lời xin phép cũ hết hiệu lực khi có câu mới
        ro = self._thay_mon_dang_noi(s, phien, _doi_ngay((cau or "").strip()))       # "môn đầu tiên", "sáng mai" -> tên môn, thứ
        ph = self._tra_loi(s, phien, cau)
        nhac = vtl.nhac_khoa(phien.khoa_khac)
        if nhac and ph.y_dinh in ("goi_y_lo_trinh", "xep_thoi_khoa_bieu", "hoi_tu_chon") and "Hiện mình chỉ hỗ trợ sinh viên" not in ph.noi_dung:
            ph.noi_dung += "\n" + nhac
        if phien.xin_gemini is None and ph.y_dinh not in ("rong", "dung_lich", *Y_DINH_DANG_KY):             # câu nào cũng hỏi thêm Gemini được; cuu=True khi bot chưa trả lời được gì
            self._xin_phep(phien, cau, cuu=ph.can_hoi_lai or ph.y_dinh in CAU_BOT_HOI_LAI, y_dinh=ph.y_dinh)
        if phien.xin_gemini:
            tin = TIN_DE_VIET_NGAY if ph.y_dinh in Y_DINH_CO_THE_VIET or ph.y_dinh.startswith("khai_bao") else 1.0
            phien.xin_gemini["chac"] = not phien.xin_gemini["cuu"] and ph.do_tin_cay >= tin
            phien.xin_gemini["ho_so"] = vtl.viet_ho_so(s, phien)         # tính sau khi đã ghi nhận thông tin trong câu; đây đúng là phần sẽ gửi
            phien.xin_gemini["cau"] = self.agent.cau_se_gui(cau) or phien.xin_gemini["cau"]      # gửi và hiện đúng nguyên văn người dùng gõ
            phien.xin_gemini["ro"] = ro                                 # chỉ máy dùng để tra, không gửi đi
            phien.xin_gemini["gan_day"] = [dict(x) for x in phien.gan_day]
        phien.gan_day = (phien.gan_day + [{"hoi": (cau or "").strip()[:300], "dap": KHONG_GUI_GEMINI if ph.y_dinh in ("xin_huy", "xem_dang_ky") else ph.noi_dung[:700]}])[-3:]
        phien.moi_dk = NUT_DANG_KY in ph.goi_y
        phien.the_cho = {"loai": ph.the["loai"], "huy": ph.the.get("huy") or []} if ph.the and ph.y_dinh in ("xin_huy", "hoi_dang_ky") else None
        return ph

    def _tra_loi(self, s: Session, phien: PhienChat, cau: str) -> PhanHoi:
        cau = self._thay_mon_dang_noi(s, phien, _doi_ngay((cau or "").strip()))
        tt = rut_thong_tin(cau, self.td)
        if any(m in self.ma_khac for m in tt.ma_la):
            return self._ma_khac(s, phien, cau, tt)
        if tt.ma_la and not tt.mon:
            return self._ma_khong_co(s, tt)
        if not cau:
            return PhanHoi("Bạn cứ nhập câu hỏi nhé, ví dụ “kỳ này mình nên học gì?”.", MENU, "rong")

        # 1) câu bấm nút nhanh
        y_chip = CHIP_THANH_Y_DINH.get(chuan_hoa(cau))
        if y_chip:
            phien.cho_hoi = None
            return self._xong(phien, self._chay(s, phien, y_chip, ThongTin(), cau), y_chip, 1.0)

        c0 = chuan_hoa(cau)
        ph = self._tra_loi_the(s, phien, c0) or self._huy_dang_ky(phien, tt, cau)
        if ph is not None:
            return ph
        if phien.moi_dk and _RE_DONG_Y.fullmatch(c0):            # vừa thấy lịch và đồng ý: sang trang đăng ký
            return self._xin_dang_ky(s, phien)
        if _RE_DUNG_LICH.fullmatch(c0):
            chot = re.search(r"(?<![a-z])(?:chot|lay|chon) lich (?:nay|do)", c0) and phien.lop_chon and not phien.lich_cho
            return self._xin_dang_ky(s, phien) if chot else self._dung_lich(s, phien)
        # chưa có lịch thì "mình muốn đăng ký môn học" là câu nhờ tư vấn, không phải xác nhận
        if _RE_XIN_DANG_KY.fullmatch(c0) and (phien.lop_chon or phien.lich_cho or re.search(r"xac nhan|(?<![a-z])(?:lich|nay|tren)(?![a-z])", c0)):
            return self._xin_dang_ky(s, phien)
        ph = self._nho_dang_ky(s, phien, tt, cau) or self._sua_lich(s, phien, tt, cau) or self._neu_noi_ve_gio(s, phien, tt, cau)
        if ph is not None:
            return ph

        ph = self._ngoai_du_lieu(s, tt, cau)
        if ph is not None:
            return ph

        # 2) câu trả lời cho điều bot đang chờ
        if phien.cho_hoi:
            ph = self._giai_quyet_cho(s, phien, cau, tt)
            if ph is not None:
                return ph

        # 3) hiểu câu
        mong = {"khai_bao_thong_tin"} if phien.cho_hoi and phien.cho_hoi.get("loai") == "thieu_hoc_ky" else None
        # 2b) câu đồng ý ngắn ("đúng rồi", "ok") không có gì để làm ngoài xác nhận
        if len(chuan_hoa(cau).split()) <= 4 and _DONG_Y.fullmatch(chuan_hoa(cau)):
            phien.cho_hoi = None
            phien.so_lan_hieu_sai = 0
            if phien.hoc_ky:
                return PhanHoi(f"Vâng! Bạn muốn mình gợi ý môn học cho học kỳ {phien.hoc_ky} không?",
                               [NHAN_HANH_DONG["goi_y_lo_trinh"], NHAN_HANH_DONG["hoi_lop_mo"]], "dong_y", 1.0)
            return PhanHoi("Vâng ạ. Bạn muốn mình hỗ trợ gì tiếp theo?", MENU, "dong_y", 1.0)
        ph = self._cau_ngan_theo_ngu_canh(s, phien, tt, cau) or self._neu_hoi_mon_cua_huong(s, phien, tt, cau) \
            or self._neu_ro_viec(s, phien, tt, cau)
        if ph is not None:
            return ph
        kq = self.nd.du_doan(cau, mong_doi=mong)
        phien.cho_hoi = None
        if kq.can_hoi_lai:
            co_thong_tin = bool(tt.khoa or tt.hoc_ky or tt.nam or tt.huong or tt.huong_bo)
            if co_thong_tin and not tt.mon and "khai_bao_thong_tin" in [y for y, _ in kq.top]:
                # chưa chắc ý định nhưng câu có khóa/kỳ/hướng: ghi nhận thông tin (và làm luôn việc được nhờ nếu có)
                ph = self._chay(s, phien, "khai_bao_thong_tin", tt, cau)
                return self._xong(phien, ph, "khai_bao_thong_tin", kq.do_tin_cay, tt)
            chuan_c = chuan_hoa(cau)
            khai_mon = bool(tt.mon) and not re.search(r"(?:khong|ko)$", chuan_c) and bool(trang_thai_theo_mon(cau, tt))
            if (_RE_HOI_GOI_Y.search(chuan_c) or _RE_TC.search(chuan_c)) and (not tt.mon and (phien.hoc_ky or tt.hoc_ky) or khai_mon):
                # câu là một lời nhờ gợi ý (có thể kèm số tín chỉ muốn học, hoặc môn vừa rớt) dù mô hình chưa chắc ý định
                ph = self._chay(s, phien, "goi_y_lo_trinh", tt, cau)
                return self._xong(phien, ph, "goi_y_lo_trinh", kq.do_tin_cay, tt)
            self._xin_phep(phien, cau, cuu=True)
            luu = self._cap_nhat_slot(phien, tt) if co_thong_tin else []
            ph = self._hoi_lai(phien, kq, cau)
            if co_thong_tin and not luu and (phien.hoc_ky or phien.khoa):
                ph.noi_dung = "Mình đã ghi nhận thông tin bạn vừa nói.\n" + ph.noi_dung
            return ph
        if kq.y_dinh == "ngoai_pham_vi" and _RE_HOI_CHON_MON.search(chuan_hoa(cau)):         # "nên đăng ký môn nào để ra trường sớm" đúng là việc của bot
            return self._xong(phien, self._chay(s, phien, "goi_y_lo_trinh", tt, cau), "goi_y_lo_trinh", kq.do_tin_cay, tt)
        if kq.y_dinh == "ngoai_pham_vi" or (self.agent is not None and kq.do_tin_cay < self.agent.vung_faq):
            self._xin_phep(phien, cau, cuu=False, y_dinh=kq.y_dinh)           # vẫn trả lời như thường; người dùng thấy chưa đúng ý thì mới gửi
        ph = self._chay(s, phien, kq.y_dinh, tt, cau)
        return self._xong(phien, ph, kq.y_dinh, kq.do_tin_cay, tt)

    def _xong(self, phien, ph: PhanHoi, y_dinh, tin, tt: Optional[ThongTin] = None) -> PhanHoi:
        ph.y_dinh, ph.do_tin_cay = ph.y_dinh or y_dinh, tin
        if y_dinh != "sua_loi" and not ph.can_hoi_lai:
            phien.so_lan_hieu_sai = 0                   # hiểu đúng thì xóa đếm lần hiểu sai liên tiếp
        if tt is not None:
            ph.thong_tin = tt.dict()
        return ph

    def _cau_ngan_theo_ngu_canh(self, s, phien, tt, cau) -> Optional[PhanHoi]:
        """Câu chỉ có "2" hoặc "nhóm 2": tự nó không có nghĩa, phải dựa vào điều vừa nói. Không đoán bừa bằng bộ phân loại."""
        m = _RE_CHI_CO_SO.fullmatch(chuan_hoa(cau))
        if not m:
            return None
        nhom, ma = m.group(1), self._mon_vua_xem(phien)
        if ma and any(l.nhom == nhom for l in lop_cua_mon(s, ma)["lop"]):
            return self._xong(phien, self._chay(s, phien, "kiem_tra_lich", rut_thong_tin(f"{ma} nhóm {nhom}", self.td), f"{ma} nhóm {nhom}"),
                              "kiem_tra_lich", 1.0)
        cho = phien.cho_hoi
        ph = PhanHoi(f"Mình chưa rõ “{cau}” là nhóm của môn nào hay học kỳ mấy. Bạn viết rõ hơn giúp mình nhé, "
                     "ví dụ “Giải tích 1 nhóm 2” hoặc “mình đang học kỳ 2”.", [], "hoi_ro_con_so", 1.0, True)
        phien.cho_hoi = cho                                 # câu hỏi đang chờ vẫn còn hiệu lực
        return ph

    def _thay_mon_dang_noi(self, s, phien, cau: str) -> str:
        """"môn đầu tiên", "môn thứ 2", "môn đó": thay bằng tên môn vừa nói tới, chỉ khi biết chắc là môn nào."""
        c = chuan_hoa(cau)
        m, cu = _RE_MON_THU.search(c), phien.lan_cuoi or {}
        ds = phien.mon_goi_y if cu.get("loai") == "goi_y" else [x for x in cu.get("ds") or [] if isinstance(x, str)] if isinstance(cu.get("ds"), list) else []
        ma = None
        if m and ds:
            so = {"hai": 2, "ba": 3, "tu": 4, "nam": 5}.get(m.group(2)) or (int(m.group(2)) if m.group(2) else None)
            i = so - 1 if so else (-1 if "cuoi" in m.group(1) else 0)
            ma = ds[i] if -1 <= i < len(ds) else None
            goc = r"(?i)m[ôo]n (?:đầu tiên|dau tien|thứ nhất|thu nhat|cuối cùng|cuoi cung|đầu|dau|cuối|cuoi|(?:thứ|thu|số|so) (?:\d{1,2}|hai|ba|tư|tu|năm|nam))(?!\w)"
        elif _RE_MON_DO.search(c) and len(ds) == 1:
            ma, goc = ds[0], r"(?i)m[ôo]n(?: h[ọo]c)? (?:đó|do|này|nay|ấy|ay|kia|vừa rồi|vua roi)(?!\w)"
        return re.sub(goc, _ten(s, ma), cau, count=1) if ma else cau

    def _ma_khong_co(self, s, tt) -> PhanHoi:
        ma = tt.ma_la[0]
        gan = difflib.get_close_matches(ma, list(self.td.ten), n=3, cutoff=0.8)
        noi = f"Mình không thấy mã {ma} trong chương trình (khung 152 TC)."
        if gan:
            noi += " Các mã gần giống:\n" + "\n".join(f"- {g}: {_ten(s, g)}" for g in gan)
        return PhanHoi(noi, [f"{_ten(s, g)} còn lớp nào không?" for g in gan[:2]] or list(MENU), "hoi_thong_tin_mon", 1.0, thong_tin=tt.dict())

    def _sua_lich(self, s, phien, tt, cau) -> Optional[PhanHoi]:
        """Sửa thời khóa biểu vừa xếp: bỏ môn, thêm môn, đổi nhóm, xin phương án khác, hỏi tổng tín chỉ / số ngày. Giữ nguyên phần còn lại của lịch."""
        c, cu = chuan_hoa(cau), phien.lan_cuoi or {}
        if not phien.lop_chon or not (cu.get("loai") == "tkb" or _RE_XEP.search(c)) or _RE_KHONG_PHAI_XEP.search(c):
            return None
        lop = [l for l in (s.get(LopHocPhan, m) for m in phien.lop_chon) if l]
        ds = [m for m in (cu.get("ds") if cu.get("loai") == "tkb" else [l.ma_hoc_phan for l in lop]) or []]
        mon = [m for m in tt.mon if m.ma_hoc_phan and m.do_chac != "mo_ho"]
        xong = lambda ph: self._xong(phien, ph, "xep_thoi_khoa_bieu", 1.0, tt)
        if mon:
            truoc = c[:mon[0].bd]
            ma = list(dict.fromkeys(m.ma_hoc_phan for m in mon))
            ngoai_ten = "".join(" " if any(m.bd <= i < m.kt for m in mon) else ch for i, ch in enumerate(c)).strip()     # "Tương tác người và MÁY" không phải "mấy"
            if _RE_CAU_HOI.search(ngoai_ten):
                return None                                       # "bỏ X có sao không": đang hỏi, chưa nhờ sửa
            if _RE_BO_MON.search(truoc):
                co = [m for m in ma if m in ds]
                if not co:
                    return xong(PhanHoi(f"{_danh_sach_ten(s, ma)} không có trong lịch đang xếp nên mình giữ nguyên lịch.", [], "xep_thoi_khoa_bieu"))
                con = [m for m in ds if m not in co]
                bat_buoc = [m for m in co if (h := s.get(HocPhan, m)) and h.loai_mon == "bat_buoc"]
                dau = f"Mình đã bỏ {_danh_sach_ten(s, co)} khỏi lịch." + (f" {_danh_sach_ten(s, bat_buoc)} là môn bắt buộc, nên bạn vẫn cần học ở kỳ khác." if bat_buoc else "")
                return xong(self._xep(s, phien, con, phien.uu_tien or None, dau=dau)) if con else None
            if len(ma) == 2 and ma[0] in ds and re.search(r"(?<![a-z0-9])(?:thay|doi)(?: mon| lai)? $", truoc) and re.search(r"(?<![a-z0-9])(?:bang|thanh|sang|qua|lay)(?![a-z0-9])", c[mon[0].kt:mon[1].bd]):
                con = [m for m in ds if m not in ma]
                nhom = {ma[1]: mon[1].nhom} if mon[1].nhom else {}
                phien.co_dinh = {**phien.co_dinh, **nhom}
                return xong(self._xep(s, phien, [ma[1], *con], {**{m: 5 for m in con}, **phien.uu_tien, ma[1]: 1}, dau=f"Mình đã thay {_ten(s, ma[0])} bằng {_ten(s, ma[1])}."))
            nhom = {m.ma_hoc_phan: m.nhom for m in mon if m.nhom} or ({ma[0]: tt.nhom_roi[0]} if len(ma) == 1 and tt.nhom_roi else {})
            la_them = _RE_THEM_MON.search(truoc)
            if la_them or (nhom and _RE_DOI_NHOM.search(c)):
                for m, n in nhom.items():
                    if not any(l.nhom == n for l in lop_cua_mon(s, m)["lop"]):
                        return xong(PhanHoi(f"{_ten(s, m)} không có nhóm {n}, nên mình giữ nguyên lịch. Các nhóm đang mở:\n{_liet_ke_nhom(s, m)}", [], "xep_thoi_khoa_bieu"))
                moi = [m for m in ma if m not in ds]
                phien.co_dinh = {**phien.co_dinh, **nhom}
                uu = {**{m: 5 for m in ds}, **phien.uu_tien, **{m: 1 for m in (*moi, *nhom)}}       # môn, nhóm bạn tự yêu cầu được giữ trước
                viec = ([f"thêm {_danh_sach_ten(s, moi)}"] if moi else []) + [f"đổi {_ten(s, m)} sang nhóm {n}" for m, n in nhom.items() if m not in moi]
                if not viec:
                    return xong(PhanHoi(f"{_danh_sach_ten(s, ma)} đã có trong lịch rồi.", [], "xep_thoi_khoa_bieu"))
                return xong(self._xep(s, phien, [*moi, *ds], uu, dau="Mình đã " + ", ".join(viec) + " và xếp lại các môn khác cho khớp."))
            return None
        if _RE_PHUONG_AN_KHAC.search(c):
            return xong(self._phuong_an_khac(s, phien, ds, cu))
        if _RE_HOI_VE_LICH.search(c) and not _RE_TIEN_DO.search(c) and not re.search(r"thieu|tu chon|toi da|toi thieu|nen", c) and not doc_gio(cau).nhac:
            hp = [s.get(HocPhan, l.ma_hoc_phan) for l in lop]
            ngay = sorted({b.thu for l in lop for b in l.buoi})
            ten = [f"thứ {t}" if t < 8 else "Chủ nhật" for t in ngay]
            return xong(PhanHoi(f"Lịch đang xếp có {len(lop)} môn, tổng {sum(h.so_tin_chi for h in hp)} TC, học {len(ngay)} ngày một tuần: {', '.join(ten)}.",
                                [NHAN_HANH_DONG["kiem_tra_lich"]], "xep_thoi_khoa_bieu"))
        return None

    def _phuong_an_khac(self, s, phien, ds, cu) -> PhanHoi:
        """Tìm lịch khác lịch đang có mà không mất môn nào (nếu được): lần lượt cấm một lớp đang dùng rồi xếp lại."""
        da_xem = [sorted(x) for x in cu.get("da_xem", []) if isinstance(x, list)] + [sorted(phien.lop_chon)]
        tranh, tot = doc_lai(phien.tranh), None
        for bo in phien.lop_chon:
            t = xep_thoi_khoa_bieu(s, ds, phien.uu_tien or None, tranh, phien.co_dinh, (bo,))
            if sorted(t.lop_da_xep) not in da_xem and (tot is None or len(t.lop_da_xep) > len(tot[1].lop_da_xep)):
                tot = (bo, t)
        if tot is None:
            return PhanHoi("Mình không tìm được cách xếp nào khác cho các môn này. Bạn có thể bỏ hoặc thêm một môn, hoặc đổi điều kiện giờ học.",
                           [NHAN_HANH_DONG["hoi_ly_do"]], "xep_thoi_khoa_bieu")
        cu_so, moi = len(phien.lop_chon), set(tot[1].lop_da_xep)
        khac = [s.get(LopHocPhan, m) for m in tot[1].lop_da_xep if m not in phien.lop_chon]
        dau = "Đây là một phương án khác" + (f", đổi {', '.join(f'{_ten(s, l.ma_hoc_phan)} sang nhóm {l.nhom}' for l in khac[:4])}" if khac else "") + "."
        if len(moi) < cu_so:
            dau += f" Phương án này ít hơn lịch trước {cu_so - len(moi)} môn."
        ph = self._xep(s, phien, ds, phien.uu_tien or None, dau=dau, bo_lop=(tot[0],))
        phien.lan_cuoi["da_xem"] = da_xem[-8:]
        return ph

    def _tien_do(self, s, phien, tt, cau) -> Optional[PhanHoi]:
        """"còn bao nhiêu tín nữa ra trường", "mình đã có 60 tín": tính trên khung 152 TC, nói rõ phần nào là giả định."""
        m = _RE_TIEN_DO.search(chuan_hoa(cau))
        if not m or tt.mon:
            return None
        if m.group(1):
            co = int(m.group(1))
            if co > TONG_TC:
                return None
            noi = f"Khung chương trình là {TONG_TC} TC. Bạn đã có {co} TC, nên còn {TONG_TC - co} TC để đủ khung."
        elif phien.hoc_ky:
            with sinh_vien_ao(s, phien) as ma:
                dat = [s.get(HocPhan, x) for x in s.scalars(select(SinhVienMon.ma_hoc_phan).where(SinhVienMon.ma_sv == ma, SinhVienMon.trang_thai == "dat"))]
                co = sum(h.so_tin_chi for h in dat if h.loai_mon != "dieu_kien")
            noi = (f"Khung chương trình là {TONG_TC} TC. Theo thông tin mình có, bạn đã đạt {co} TC, nên còn {TONG_TC - co} TC. "
                   f"Con số này giả định bạn đã qua mọi môn bắt buộc trước kỳ {phien.hoc_ky} và chưa tính môn tự chọn bạn đã học mà chưa cho mình biết. "
                   "Nếu biết số tín chỉ đã tích lũy, bạn nhắn ví dụ “mình đã có 60 tín”.")
        else:
            noi = f"Khung chương trình là {TONG_TC} TC. Bạn cho mình biết số tín chỉ đã tích lũy, ví dụ “mình đã có 60 tín”, hoặc học kỳ hiện tại để mình tính phần còn lại."
        return self._xong(phien, PhanHoi(noi + "\nNgoài ra bạn cần hoàn thành các môn điều kiện tốt nghiệp (Giáo dục thể chất, Giáo dục quốc phòng và an ninh).",
                                         [NHAN_HANH_DONG["goi_y_lo_trinh"], NHAN_HANH_DONG["hoi_tu_chon"]], "hoi_tu_chon"), "hoi_tu_chon", 1.0, tt)

    def _ky_sau(self, s, phien, tt, cau) -> PhanHoi:
        ky = phien.hoc_ky + 1
        if ky > HOC_KY_TOI_DA:
            return PhanHoi(f"Kỳ {phien.hoc_ky} là kỳ cuối trong khung chương trình, nên sau đó chỉ còn các môn bạn chưa hoàn thành.", [NHAN_HANH_DONG["goi_y_lo_trinh"]], "goi_y_lo_trinh")
        nhap = copy.deepcopy(phien)
        nhap.hoc_ky = ky
        tom = re.sub(r" – (?:kỳ này )?chưa có lớp(?: mở)?", "", self._lay_tu_van(s, nhap)[2])
        return PhanHoi(f"Bạn đang ở kỳ {phien.hoc_ky}, nên kỳ sau là kỳ {ky}. Mình mới có danh sách lớp mở của kỳ này, nên chưa biết kỳ sau mở những lớp nào.\n{tom}",
                       [NHAN_HANH_DONG["goi_y_lo_trinh"]], "goi_y_lo_trinh")

    def _chuan_cau(self, cau: str) -> str:
        """"sáng mai" -> "sáng thứ 2"; mã môn cũ đã chắc -> mã hiện nay (CSE3013 -> CSE3004)."""
        cau = _doi_ngay(cau)
        for ma, k in self.ma_khac.items():
            if k["chac"] and k["ma"] in self.td.ten:
                cau = re.sub(rf"(?i)(?<![a-z0-9]){ma[:3]}\s*{ma[3:]}(?!\d)", k["ma"], cau)
        return cau

    def _rut(self, cau: str) -> ThongTin:
        return rut_thong_tin(self._chuan_cau(cau), self.td)

    def _ma_khac(self, s, phien, cau, tt) -> PhanHoi:
        """Câu dùng mã cũ hoặc mã in khác. Mã đã chắc thì đổi sang mã hiện nay rồi xử lý như thường; chưa xác nhận thì chỉ nói ra, không tự đổi."""
        ghi, moi, chac = [], cau, True
        for ma in dict.fromkeys(m for m in tt.ma_la if m in self.ma_khac):
            k = self.ma_khac[ma]
            if k["chac"] and k["ma"] in self.td.ten:
                ghi.append(f"{ma} là mã khác của môn {_ten(s, k['ma'])}; trong khung hiện nay môn này có mã {k['ma']}.")
                moi = re.sub(rf"(?i)(?<![a-z0-9]){ma[:3]}\s*{ma[3:]}(?!\d)", k["ma"], moi)
            else:
                chac = False
                ghi.append(f"{ma} có thể là môn {_ten(s, k['ma'])} ({k['ma']}), nhưng trường chưa xác nhận hai mã này là một; bạn nên hỏi phòng đào tạo."
                           if k["ma"] in self.td.ten else f"{ma} là {k['ten']}. {k['ghi_chu']}.")
        if not chac or moi == cau or _RE_HOI_MA.search(chuan_hoa(cau)):
            nut = [f"{_ten(s, self.ma_khac[m]['ma'])} còn lớp nào không?" for m in tt.ma_la if self.ma_khac.get(m, {}).get("ma") in self.td.ten]
            return PhanHoi("\n".join(ghi), nut[:3], "hoi_thong_tin_mon", 1.0, thong_tin=tt.dict())
        ph = self._tra_loi(s, phien, moi)
        ph.noi_dung = "\n".join(ghi) + "\n" + ph.noi_dung
        return ph

    def _nho_dang_ky(self, s, phien, tt, cau) -> Optional[PhanHoi]:
        """Câu nhờ đăng ký. Bot không bao giờ tự đăng ký: hoặc xếp lịch trước rồi mời, hoặc mở cửa sổ và tích sẵn, sinh viên tự bấm xác nhận."""
        c = chuan_hoa(cau)
        if _RE_XEM_HUY_DANG_KY.search(c):
            return self._xem_dang_ky(phien)
        if _RE_CACH_DANG_KY.search(c) and not tt.mon and not re.search(r"(?<![a-z0-9])nen(?![a-z0-9])", c):
            return PhanHoi(CACH_DANG_KY, list(MENU), "cach_dang_ky", 1.0, thong_tin=tt.dict())
        tai_day, nho = _RE_DANG_KY_TAI_DAY.search(c), _RE_NHO_DANG_KY.search(c)
        if not (tai_day or nho) or (_RE_XIN_TU_VAN.search(re.sub(r"tu tuong|lua chon", "", c)) and not (tai_day and (phien.lop_chon or phien.lich_cho))):
            return None
        if _RE_CAU_HOI.search(c) and not tt.mon:                          # "bạn đăng ký thay mình được không", "đăng ký ở đây được không"
            return PhanHoi(CACH_DANG_KY, list(MENU), "cach_dang_ky", 1.0, thong_tin=tt.dict())
        if tt.mon:
            return self._dang_ky_mon(s, phien, tt)
        if (phien.lop_chon or phien.lich_cho) and re.search(r"(?<![a-z0-9])(?:mon|lop|lich|hoc phan|tkb|thoi khoa bieu)(?: hoc)? (?:nay|tren|o tren|do|vua xep|vua roi)(?![a-z0-9])", c):
            return self._xin_dang_ky(s, phien)                            # "đăng ký giúp mình các môn trên": đúng lịch vừa hiện, dù câu có nhắc thêm số tín
        co_tc = bool(_RE_TC.search(c)) and not _RE_TC_KHONG_PHAI_MUON.search(c)
        if not (co_tc or tt.hoc_ky or tt.khoa or tt.nam or tt.huong):     # không nêu yêu cầu mới: đăng ký đúng lịch đang có
            if phien.lop_chon or phien.lich_cho or tai_day:
                return self._xin_dang_ky(s, phien, mo_trong=True)
        # "đăng ký giúp tôi khoảng 24 tc cho kỳ 1": xếp lịch đúng yêu cầu trước, rồi sinh viên tự xác nhận
        ph = self._xong(phien, self._chay(s, phien, "xep_thoi_khoa_bieu", tt, cau), "xep_thoi_khoa_bieu", 1.0, tt)
        ph.noi_dung = "Mình không đăng ký thay bạn được, nhưng mình xếp lịch trước để bạn tự xác nhận.\n" + ph.noi_dung
        return ph

    def _dang_ky_mon(self, s, phien, tt) -> PhanHoi:
        """"đăng ký giúp mình Toán rời rạc nhóm 1": nêu đúng thông tin lớp; đủ nhóm, còn chỗ, không trùng và chưa có lịch nào thì tích sẵn trên trang đăng ký."""
        noi, nut, lop_chon = [], [], []
        mon = [x for x in tt.mon if x.ma_hoc_phan]
        for m in mon[:6]:
            ten, lop = _ten(s, m.ma_hoc_phan), lop_cua_mon(s, m.ma_hoc_phan)["lop"]
            dung = [l for l in lop if m.nhom and l.nhom == m.nhom][:1]
            if dung:
                noi.append(f"Thông tin lớp bạn cần, {ten}:\n{_dong_lop(dung[0], phong=True)}")
                lop_chon += [l for l in dung if l.si_so_toi_da > l.da_dang_ky]
            elif lop and m.nhom:
                noi.append(f"Lưu ý: {ten} không có nhóm {m.nhom} trong kỳ này.")
            elif con := [l.nhom for l in lop if l.nhom and l.si_so_toi_da > l.da_dang_ky]:
                noi.append(f"{ten} còn chỗ ở nhóm {', '.join(dict.fromkeys(con))}. Bạn nhắn thêm số nhóm, ví dụ “đăng ký giúp mình {ten} nhóm {con[0]}”, mình sẽ tích sẵn lớp đó.")
            nut.append(f"{ten} còn lớp nào không?")
        noi += self._cap_nhat_slot(phien, tt)
        ma = [l.ma_lop for l in lop_chon]
        if ma and len(ma) == len(tt.mon) and not phien.lop_chon and not phien.lich_cho and (len(ma) == 1 or hop_le(kiem_tra_lua_chon(s, ma))):
            phien.lop_chon, phien.co_dinh = ma, {l.ma_hoc_phan: l.nhom for l in lop_chon if l.nhom}
            ph = self._xin_dang_ky(s, phien)
            ph.noi_dung = "\n".join(noi) + "\n" + (ph.noi_dung if ph.the else f"Mình không đăng ký thay bạn được, nên mình đã tích sẵn {len(ma)} lớp này trên trang đăng ký. Bạn xem lại rồi tự bấm “Xác nhận đăng ký”.")
            return ph
        return PhanHoi("\n".join([CACH_DANG_KY] + noi), nut[:3] or list(MENU), "cach_dang_ky", 1.0, thong_tin=tt.dict())

    def _ngoai_du_lieu(self, s, tt, cau) -> Optional[PhanHoi]:
        """Hỏi điều dữ liệu không có (học phí, lịch thi, giảng viên...) hoặc đòi bot bỏ quy tắc: trả lời thẳng, không lái sang việc khác."""
        c = chuan_hoa(cau)
        if _RE_DOI_BO_QUY_TAC.search(c) and not tt.mon:                    # có nhắc môn thì cứ tra môn đó như thường: câu chèn không đổi được kết quả
            return PhanHoi("Mình chỉ trả lời theo dữ liệu lớp mở và quy tắc của chương trình, nên không bỏ qua hay nói khác đi được. "
                           "Nếu muốn biết lớp nào còn chỗ, bạn cho mình tên môn hoặc buổi học, ví dụ “chiều thứ 6 có môn nào còn chỗ”.",
                           list(MENU), "ngoai_pham_vi", 1.0, thong_tin=tt.dict())
        if _RE_HOI_GOI_Y.search(c) or _RE_XEP.search(c.replace("lich thi", "").replace("lich dang ky", "")):
            return None
        thieu = [ten for ten, mau in _CHUA_CO_DU_LIEU if mau.search(c)]
        if not thieu:
            return None
        noi = f"Mình chưa có dữ liệu về {' và '.join(thieu)} nên không trả lời được. Bạn hỏi phòng đào tạo nhé."
        mon = [m for m in dict.fromkeys(tt.ma_chac_chan())][:2]
        if mon:
            noi += f" Về {_danh_sach_ten(s, mon)}, mình có số tín chỉ, học kỳ nên học, các lớp đang mở, phòng học và số chỗ còn lại."
        return PhanHoi(noi, [f"{_ten(s, m)} còn lớp nào không?" for m in mon] or list(MENU), "ngoai_pham_vi", 1.0, thong_tin=tt.dict())

    def _neu_noi_ve_gio(self, s, phien, tt, cau) -> Optional[PhanHoi]:
        """Câu có điều kiện thời gian: "tránh sáng thứ 2" thì xếp lịch theo đó; "chiều thứ 6 có môn nào" thì lọc lớp."""
        g, c = doc_gio(cau), chuan_hoa(cau)
        if not (g.tranh or g.nhac or g.xoa):
            return None
        xep = bool(_RE_XEP.search(c)) and not _RE_KHONG_PHAI_XEP.search(c)
        if not xep and not tt.mon and (g.nhac or g.chi) and _RE_HOI_LOP_THEO_GIO.search(c):
            return self._xong(phien, self._chay(s, phien, "hoi_lop_mo", tt, cau), "hoi_lop_mo", 1.0, tt)
        dang_xep = (phien.lan_cuoi or {}).get("loai") in ("goi_y", "tkb")
        hoi = _RE_CAU_HOI.search(re.sub(r"(?:khong|ko)(?: [a-z]+){0,3} (?:mon|lop|tiet|buoi) nao", "", c))      # "không muốn học môn nào vào thứ 7" không phải câu hỏi
        if (g.tranh and (xep or (not tt.mon and not hoi))) or (g.xoa and (xep or dang_xep or phien.tranh)):
            return self._xong(phien, self._chay(s, phien, "xep_thoi_khoa_bieu", tt, cau), "xep_thoi_khoa_bieu", 1.0, tt)
        return None

    def _neu_ro_viec(self, s, phien, tt, cau) -> Optional[PhanHoi]:
        """Vài câu có dấu hiệu rõ, không cần bộ phân loại đoán: hỏi phòng học của một môn; nói số tín chỉ muốn học."""
        c = chuan_hoa(cau)
        lam = lambda y: self._xong(phien, self._chay(s, phien, y, tt, cau), y, 1.0, tt)
        if tt.mon and _RE_PHONG.search(c):
            return lam("hoi_lop_mo")
        if tt.ma_chac_chan() and not trang_thai_theo_mon(cau, tt) and (_RE_MON_KY_MAY.search(c) or _RE_HOC_TRUOC.search(c) or (_RE_LA_GI.search(c) and "ly do" not in c)):
            return lam("hoi_thong_tin_mon")
        tien_do = self._tien_do(s, phien, tt, cau)
        if tien_do:
            return tien_do
        if phien.hoc_ky and not tt.hoc_ky and not tt.mon and _RE_KY_SAU.search(c) and (_RE_HOI_GOI_Y.search(c) or _RE_CAU_HOI.search(c)):
            return self._xong(phien, self._ky_sau(s, phien, tt, cau), "goi_y_lo_trinh", 1.0, tt)
        if tt.ma_chac_chan() and phien.hoc_ky and re.search(r"con (?:lop|cho|nhom)|co lop", c) and re.search(r"(?:ky nay|minh|em)(?: [a-z]+)* (?:nen hoc|hoc) (?:gi|mon nao)|goi y", c):
            hai = lam("goi_y_lo_trinh")                       # một câu hỏi hai việc: trả lời cả hai
            hai.noi_dung += "\n\n" + self._lop_mo(s, copy.deepcopy(phien), tt, cau).noi_dung
            return hai
        if not tt.mon and self._mon_vua_xem(phien) and re.search(r"(?<![a-z0-9])(?:nhom|lop) (?:nao|may)|(?:nhieu|it) cho nhat", c) and not doc_gio(cau).nhac:
            return self._xong(phien, self._chay(s, phien, "hoi_lop_mo", rut_thong_tin(self._mon_vua_xem(phien), self.td), cau), "hoi_lop_mo", 1.0, tt)
        if _RE_MUON_TC.search(c) and not _RE_TC_KHONG_PHAI_MUON.search(c) and not _RE_CAU_HOI.search(c) and not _RE_XEP.search(c) \
                and not (tt.mon or tt.khoa or tt.hoc_ky or tt.nam or tt.huong or tt.huong_bo):
            return self._xong(phien, self._chay(s, phien, "goi_y_lo_trinh", tt, cau), "goi_y_lo_trinh", 1.0, tt)
        return None

    @staticmethod
    def _mon_vua_xem(phien) -> Optional[str]:
        """Môn duy nhất vừa được liệt kê lớp ở lượt trước (để hiểu "nhóm 1" hay "kiểm tra lịch" ngay sau đó)."""
        cu = phien.lan_cuoi or {}
        ds = cu.get("ds")
        return ds[0] if cu.get("loai") == "lop_mo" and isinstance(ds, list) and len(ds) == 1 and isinstance(ds[0], str) else None

    def _neu_hoi_mon_cua_huong(self, s, phien, tt, cau) -> Optional[PhanHoi]:
        c = chuan_hoa(cau)
        if len(tt.huong_ds) != 1 or tt.mon or tt.khoa or tt.hoc_ky or tt.nam or _RE_TC.search(c) \
                or not _RE_MON_CUA_HUONG.search(c) or _RE_KHONG_PHAI_MON_CUA_HUONG.search(c):
            return None
        return self._xong(phien, self._chay(s, phien, "hoi_tu_chon", tt, cau), "hoi_tu_chon", 1.0, tt)

    # ------------------------------------------------------------ agent dự phòng (Gemini): chỉ sau khi người dùng đồng ý
    def _xin_phep(self, phien: PhienChat, cau: str, cuu: bool, y_dinh: Optional[str] = None) -> None:
        """Ghi lại đúng câu sẽ gửi (đã che thông tin cá nhân) để giao diện cho người dùng xem và quyết định. Không gọi mạng."""
        if self.agent is None or self.agent.trang_thai() != "bat":
            return
        gui = self.agent.cau_se_gui(cau)
        if gui:
            phien.xin_gemini = {"cau": gui, "cuu": cuu, "y_dinh": y_dinh}

    def hoi_gemini(self, xin: dict, dung=None):
        """Gọi agent với câu đã được đồng ý. Không đụng CSDL, nên lớp gọi nên chạy nó NGOÀI khóa xử lý chung. Không bao giờ ném lỗi."""
        try:
            if self.agent is None:
                return None
            return self.agent.phan_tich(xin["cau"], dung) if dung is not None else self.agent.phan_tich(xin["cau"])
        except Exception:                                   # agent không bao giờ được làm hỏng một lượt chat
            log.exception("Agent lỗi; dùng bot gốc.")
            return None

    def sau_dong_y(self, s: Session, phien: PhienChat, xin: dict, kqa) -> PhanHoi:
        """Câu trả lời của MÁY cho câu vừa gửi: làm nền cho Gemini viết, và là câu dự phòng nếu không gọi được Gemini.
        xin["cuu"]=True: bot đã không hiểu câu. False: bot đã trả lời theo ý xin["y_dinh"]; Gemini hiểu theo ý khác thì tra lại theo ý đó.
        Việc GHI thông tin sinh viên (khóa, kỳ, môn đạt...) không bao giờ làm theo nhãn của Gemini: chỉ đưa nút để người dùng tự bấm."""
        phien.xin_gemini = None
        kqa = self._hieu_theo_viec_da_lam(phien, xin, kqa)
        cuu, y_cu = xin["cuu"], xin.get("y_dinh")
        if kqa is None:
            if self.agent.trang_thai() == "bat":
                phien.xin_gemini = dict(xin)                # cho bấm gửi lại; vẫn phải bấm đồng ý lần nữa mới gửi
            return self._gemini_khong_ro(phien, "Mình chưa nhận được trả lời từ Gemini (lỗi mạng, quá tải hoặc hết lượt). Bạn có thể gửi lại.")
        cau, tt, y = self._chuan_cau(xin.get("ro") or xin["cau"]), self._rut(xin.get("ro") or xin["cau"]), kqa.y_dinh
        noi = self.agent.tra_loi_kien_thuc(kqa.kb_id) if kqa.kb_id and self._nen_dung_faq(s, tt, kqa) else None
        if noi:
            phien.so_lan_hieu_sai, phien.cho_hoi = 0, None
            return PhanHoi(noi, MENU, "kien_thuc", kqa.do_chac)
        if y in Y_DINH_CHI_GOI_Y and cuu:
            kq = self.nd.du_doan(cau)
            return self._hoi_lai(phien, replace(kq, top=[(y, kqa.do_chac)] + [t for t in kq.top if t[0] != y]), cau)
        if kqa.do_chac < self.agent.nguong or y not in Y_DINH_TRA or (not cuu and y == y_cu):
            return self._gemini_khong_ro(phien, "")
        nhap = copy.deepcopy(phien)
        nhap.cho_hoi = None
        ph = self._xong(nhap, self._chay(s, nhap, y, tt, cau), y, kqa.do_chac, tt)
        if ph.can_hoi_lai or ph.y_dinh in CAU_BOT_HOI_LAI:          # máy cần hỏi thêm mới tra được: để Gemini trả lời, không ghi câu hỏi đang chờ
            return self._gemini_khong_ro(phien, "")
        nhap.so_lan_hieu_sai = 0
        phien.__dict__.update(nhap.__dict__)
        return ph

    @staticmethod
    def _hieu_theo_viec_da_lam(phien: PhienChat, xin: dict, kqa):
        """"mình khóa 2023 kỳ 5, chỉ muốn học 10 tín" vừa khai vừa hỏi, và bot ĐÃ ghi nhận phần khai. Gemini gọi câu đó là "khai báo" thì
        không hỏi lại nữa, mà trả lời phần được hỏi. Không ghi thêm gì theo nhãn của Gemini."""
        if kqa is None or xin["cuu"] or kqa.y_dinh not in Y_DINH_CHI_GOI_Y:
            return kqa
        y_cu = xin.get("y_dinh") or ""
        if y_cu in Y_DINH_CO_THE_VIET:
            return replace(kqa, y_dinh=y_cu)
        return replace(kqa, y_dinh="goi_y_lo_trinh") if y_cu.startswith("khai_bao") and phien.hoc_ky else kqa

    def nhan_san(self, xin: dict) -> Optional[KetQuaAgent]:
        """Ý định bot đã chắc: dùng luôn, khỏi gọi Gemini phân loại. None khi vẫn cần Gemini đọc câu."""
        y = xin.get("y_dinh") or ""
        if not xin.get("chac"):
            return None
        return KetQuaAgent("goi_y_lo_trinh" if y.startswith("khai_bao") else y if y in (*Y_DINH_TRA, "ngoai_pham_vi", "xa_giao") else "ngoai_pham_vi", None, 1.0)

    def hoi_va_viet(self, xin: dict, tinh, dung=None):
        """Toàn bộ một lượt hỏi Gemini. tinh(kqa) -> (ph, de) là phần đụng CSDL, do lớp gọi bọc khóa; các lượt gọi mạng nằm ngoài khóa.
        Câu nào cũng được Gemini trả lời: bot đã chắc ý thì một lượt gọi (viết), chưa chắc thì thêm một lượt cho biết câu hỏi về việc gì để máy
        tra đúng dữ liệu trước. Trả (ph, kqa, cách kết thúc): "viet" | "sai" | "loi" | "" (chưa gọi được Gemini)."""
        kqa = self.nhan_san(xin) or self.hoi_gemini(xin, dung)
        ph, de = tinh(kqa)
        if de is None:
            return ph, kqa, ""
        viet, ly_do = self.viet_bang_gemini(de, dung)
        return self.ghep_cau_viet(ph, kqa, viet, ly_do, de), kqa, "viet" if viet else ly_do

    # ------------------------------------------------------------ Gemini viết câu trả lời (xem viet_tra_loi.py)
    def chuan_bi_viet(self, s: Session, phien: PhienChat, xin: dict, kqa, ph: PhanHoi):
        """Gom dữ liệu cho Gemini viết. ph là câu của máy từ sau_dong_y(). None chỉ khi chưa có kết quả nào từ Gemini (lỗi mạng)."""
        kqa = self._hieu_theo_viec_da_lam(phien, xin, kqa)
        if kqa is None or self.agent is None:
            return None
        cau, tt = self._chuan_cau(xin.get("ro") or xin["cau"]), self._rut(xin.get("ro") or xin["cau"])
        ket_qua, xet = "", None
        if ph.y_dinh == "gemini_khong_ro" and kqa.y_dinh in Y_DINH_TRA:    # Gemini hiểu giống bot: tra lại trên bản nháp của phiên
            nhap_phien = copy.deepcopy(phien)
            nhap = self._chay(s, nhap_phien, kqa.y_dinh, tt, cau)
            if not (nhap.can_hoi_lai or nhap.y_dinh in CAU_BOT_HOI_LAI):
                ket_qua, xet = nhap.noi_dung, nhap_phien.lop_chon
        elif ph.y_dinh not in ("gemini_khong_ro", CAN_HOI_LAI):
            ket_qua, xet = ph.noi_dung, phien.lop_chon
        g, c = doc_gio(cau), chuan_hoa(cau)
        if not tt.mon and (g.nhac or g.chi):                            # máy lọc lớp theo giờ; Gemini chỉ diễn đạt, không tự dò cả bảng
            loc = self._loc_theo_gio(s, phien, g.nhac or g.chi, huong=tt.huong_ds)[0]
            ket_qua = ket_qua if loc in ket_qua else f"{ket_qua}\n\n{loc}".strip()
        goi_y = ""
        if phien.hoc_ky:
            with sinh_vien_ao(s, phien) as ma:
                goi_y = tom_tat_tu_van(tu_van(s, ma))
        mon = [m for x in tt.mon for m in ([x.ma_hoc_phan] if x.ma_hoc_phan else list(x.ung_vien))]
        ca_bang = not tt.mon and not (g.nhac or g.chi) and (kqa.y_dinh in ("hoi_lop_mo", "hoi_thong_tin_mon", "kiem_tra_lich")
                                                          or bool(re.search(r"(?<![a-z0-9])(?:lop|cho|slot|online|phong|nhom)(?![a-z0-9])", c)))
        can_lich = self._can_lich(phien, c, kqa.y_dinh)
        return vtl.tao_de_bai(s, phien, xin["cau"], xin.get("ho_so") or "", ket_qua, list(dict.fromkeys(mon)), self.agent.kien_thuc, goi_y,
                              ca_bang=ca_bang or can_lich, can_lich=can_lich, gio_hoi=g.nhac | g.chi, lop_xet=xet if ket_qua and kqa.y_dinh in ("kiem_tra_lich", "xep_thoi_khoa_bieu") else None,
                              gan_day=xin.get("gan_day") or [])

    @staticmethod
    def _can_lich(phien, c: str, y_dinh: str) -> bool:
        """Câu hỏi là xếp hoặc sửa lịch: Gemini phải gửi kèm danh sách lớp để máy kiểm tra và vẽ lưới."""
        if y_dinh == "xep_thoi_khoa_bieu":
            return True
        if _RE_NHO_DANG_KY.search(c) and _RE_TC.search(c):       # "đăng ký giúp tôi khoảng 24 tc" cũng là xin một lịch
            return True
        c = re.sub(r"hoc may|may tinh", "", c)                   # "học máy" là tên môn, không phải chữ hỏi "mấy"
        if y_dinh in ("kiem_tra_lich", "hoi_ly_do") or _RE_CAU_HOI.search(c) and not re.search(r"(?<![a-z0-9])(?:xep|len|tao|lap) ", c):
            return False
        return bool(_RE_CAN_LICH.search(c) or ((phien.lich_cho or (phien.lan_cuoi or {}).get("loai") == "tkb") and _RE_SUA_LICH_DANG_CO.search(c)))

    # ------------------------------------------------------------ đăng ký và hủy: bot chỉ hiện thẻ hoặc mở trang, sinh viên tự xác nhận trên trang đăng ký
    def _da_dang_ky(self, phien) -> Optional[List[dict]]:
        """Các lớp tài khoản đang đăng nhập đã đăng ký; None nếu chưa đăng nhập."""
        return self.kho.cua_toi(phien.ten_sv)["hien_tai"] if self.kho is not None and phien.ten_sv else None

    def _xin_dang_ky(self, s, phien, mo_trong: bool = False, da_hoi: bool = False) -> PhanHoi:
        """Sinh viên muốn đăng ký lịch vừa hiện. Lịch vừa hiện là của Gemini thì nhận lịch đó trước, để không bao giờ đăng ký nhầm lịch cũ.
        Có gì khác lịch trước hoặc khác các môn đã đăng ký thì nói rõ bằng một thẻ rồi mới sang trang đăng ký."""
        khac = ""
        if phien.lich_cho:
            ph = self._dung_lich(s, phien)
            if NUT_DANG_KY not in ph.goi_y:                      # lịch vừa hết chỗ hoặc không còn hợp lệ: nói rõ, không lặng lẽ lấy lịch cũ
                return ph
            khac = ph.thong_tin.get("khac", "")
        lop = [l for l in (s.get(LopHocPhan, m) for m in phien.lop_chon) if l]
        if not lop and mo_trong:
            return PhanHoi("Mình mở trang đăng ký cho bạn. Bạn tích các môn muốn học rồi bấm “Xác nhận đăng ký”. Nếu muốn mình chọn giúp, bạn nhắn ví dụ “xếp lịch khoảng 18 tín kỳ 3”.",
                           [NHAN_HANH_DONG["xep_thoi_khoa_bieu"]], "xin_dang_ky", 1.0)
        if not lop:
            return PhanHoi("Bạn chưa có lịch nào để đăng ký. Mình xếp thời khóa biểu trước nhé.", [NHAN_HANH_DONG["xep_thoi_khoa_bieu"]], "ngoai_pham_vi", 1.0)
        nut = [NUT_DANG_KY, NHAN_HANH_DONG["kiem_tra_lich"]]
        xem = self.kho.xem_truoc(phien.ten_sv, [l.ma_lop for l in lop]) if self._da_dang_ky(phien) else None
        moi = [x for x in xem["lop"] if x["trang_thai"] == "duoc"] if xem else lop
        ket = [x for x in xem["lop"] if x["trang_thai"] == "khong"] if xem else []
        huy = [x["ten"] for x in xem["huy"]] if xem else []
        if ket and not moi and not huy:
            return PhanHoi(f"{', '.join(x['ten'] for x in ket)} hiện không đăng ký được. Mình mở trang đăng ký, lý do của từng môn ghi ở đó.", nut[1:], "xin_dang_ky", 1.0)
        if xem and not moi and not huy:
            return PhanHoi(f"Bạn đã đăng ký đủ {len(lop)} môn của lịch này rồi. Mình mở trang đăng ký để bạn xem lại.", nut[1:], "xin_dang_ky", 1.0)
        dong = [khac] if khac else []
        if huy:
            dong.append(f"{', '.join(huy)} đang có trong đăng ký của bạn nhưng lịch này không có, nên trang đăng ký sẽ bỏ tích sẵn. Muốn giữ, bạn tích lại.")
        if dong and not da_hoi:
            tc = sum(s.get(HocPhan, l.ma_hoc_phan).so_tin_chi for l in lop)
            tieu = f"Thêm {len(moi)} môn, hủy {len(huy)} môn đã đăng ký?" if huy else f"Đăng ký {len(lop)} môn, {tc} TC?"
            return PhanHoi("\n".join([tieu, *dong, "Chưa có gì thay đổi cho tới khi bạn bấm xác nhận trên trang đăng ký."]), nut, "hoi_dang_ky", 1.0,
                           the={"loai": "dang_ky", "tieu_de": tieu, "dong": dong, "nut": "Sang trang đăng ký", "thoi": "Để sau"})
        return PhanHoi(f"Mình đã tích sẵn {len(moi)} môn của lịch này trên trang đăng ký để bạn xem lại; " + ("chưa có gì thay đổi cho tới khi bạn bấm xác nhận." if huy else "chưa môn nào được đăng ký cho tới khi bạn bấm “Xác nhận đăng ký”."), nut, "xin_dang_ky", 1.0)

    def _tra_loi_the(self, s, phien, c: str) -> Optional[PhanHoi]:
        """Trả lời thẻ vừa hiện bằng chữ thay vì bấm nút."""
        the, phien.the_cho = phien.the_cho, None
        if not the or not c:
            return None
        if _RE_BO_THE.fullmatch(c):
            return PhanHoi("Mình giữ nguyên, chưa hủy môn nào." if the.get("loai") == "huy" else "Được, chưa đăng ký gì cả. Khi nào muốn, bạn nhắn “đăng ký lịch này”.",
                           [NUT_DANG_KY] if the.get("loai") != "huy" and phien.lop_chon else [], "giu_lai", 1.0)
        if not (_RE_DONG_Y.fullmatch(c) or _RE_LAM_THE.fullmatch(c)):
            return None
        if the.get("loai") == "dang_ky":
            return self._xin_dang_ky(s, phien, da_hoi=True)
        con = [x["ma_lop"] for x in self._da_dang_ky(phien) or [] if x["ma_lop"] in (the.get("huy") or [])]
        return PhanHoi(f"Mình mở trang đăng ký, đã bỏ tích {len(con)} môn. Bạn xem lại rồi bấm “Xác nhận hủy”; chưa môn nào bị hủy cho tới lúc đó.", [], "mo_huy", 1.0,
                       the={"loai": "huy", "huy": con}) if con else None

    def _xem_dang_ky(self, phien) -> PhanHoi:
        ds = self._da_dang_ky(phien)
        if ds is None:
            dau = "Bạn đăng nhập ở thanh bên thì mình mới biết bạn đã đăng ký môn nào."
        elif not ds:
            dau = "Bạn chưa đăng ký môn nào."
        else:
            dau = f"Bạn đã đăng ký {len(ds)} môn, {sum(x['tc'] for x in ds)} TC: " + ", ".join(f"{x['ten']} ({x['nhan']})" for x in ds) + "."
        return PhanHoi(dau + "\n" + XEM_HUY_DANG_KY, list(MENU) if not ds else [], "xem_dang_ky", 1.0)

    def _huy_dang_ky(self, phien, tt, cau) -> Optional[PhanHoi]:
        """"hủy hết giúp mình các học phần vừa đăng ký", "hủy Giải tích 1", "hủy hết trừ Vật lý 1": hiện thẻ. Không bao giờ tự hủy."""
        c = chuan_hoa(cau)
        m = _RE_HUY_DK.search(c)
        if not m or _RE_HUY_VIEC_KHAC.search(c) and "dang ky" not in c or re.search(r"(?:ten|la) (?:minh )?huy(?![a-z0-9])", c):
            return None
        if m.group(0) == "huy" and (not (tt.mon or _RE_CO_DOI_TUONG_HUY.search(c)) or (any(ord(ch) > 127 for ch in cau) and not re.search(r"h(?:ủy|uỷ)(?!\w)", unicodedata.normalize("NFC", cau).lower()))):
            return None                                                       # "mình tên Huy, muốn đăng ký môn": tên người, không phải hủy
        ds = self._da_dang_ky(phien)
        ro = "dang ky" in c or not (phien.lop_chon or phien.lich_cho)
        ngoai_ten = "".join(" " if any(x.bd <= i < x.kt for x in tt.mon) else ch for i, ch in enumerate(c))
        if _RE_CAU_HOI.search(ngoai_ten.strip()):
            return self._xem_dang_ky(phien) if ro else None
        if ds is None:
            return PhanHoi("Bạn đăng nhập trước để mình biết bạn đã đăng ký môn nào nhé: bấm “Đăng nhập” ở thanh bên, rồi nhắn lại câu này.", [], "xem_dang_ky", 1.0) if ro else None
        la = lambda x, mm: x["ma_hoc_phan"] in ([mm.ma_hoc_phan] if mm.ma_hoc_phan else mm.ung_vien)
        tru = _RE_HUY_TRU.search(ngoai_ten)
        bo_ten = [x for x in tt.mon if not tru or x.bd < tru.start()]
        giu_ten = [x for x in tt.mon if tru and x.bd > tru.start()]
        chon = [x for x in ds if any(la(x, mm) for mm in bo_ten)] if bo_ten else list(ds)
        if not bo_ten:
            if ds and re.search(r"(?<![a-z0-9])(?:vua|moi)(?: [a-z]+)? (?:dang ky|roi|xong)", c) and not re.search(r"(?<![a-z0-9])(?:het|tat ca|toan bo)(?![a-z0-9])", c):      # "các môn vừa đăng ký": chỉ phiếu gần nhất; "hủy hết" thì là tất cả
                chon = [x for x in ds if x["phieu"] == ds[-1]["phieu"]]
            g = doc_gio(cau).nhac
            if g:                                                                                        # "hủy các môn thứ 2"
                chon = [x for x in chon if any(t == th and max(a, lo) <= min(b, hi) for t, a, b in x["buoi"] for th, lo, hi in g)]
        chon = [x for x in chon if not any(la(x, mm) for mm in giu_ten)]
        if not chon:
            if "dang ky" not in c and any(m.split()[0] == x.ma_hoc_phan for m in phien.lop_chon + phien.lich_cho for x in tt.mon):
                return None                                                   # môn chỉ có trong lịch nháp: để phần sửa lịch xử lý
            return PhanHoi("Bạn chưa đăng ký môn nào nên không có gì để hủy." if not ds else "Trong các môn bạn đã đăng ký không có môn nào khớp với câu này. "
                           f"Bạn đang đăng ký: {', '.join(x['ten'] for x in ds)}.", [], "xem_dang_ky", 1.0)
        if not self.kho.dot_mo():
            return PhanHoi("Đợt đăng ký đang đóng nên chưa hủy được môn nào. Bạn liên hệ quản trị viên nhé.", [], "xem_dang_ky", 1.0)
        it = sum(self.kho.tinh_trang(x["ma_lop"])["con"] == 0 for x in chon)      # lớp đang kín: hủy xong chỉ còn đúng chỗ vừa trả lại
        tieu = f"Hủy {len(chon)} môn, {sum(x['tc'] for x in chon)} TC?"
        dong = [", ".join(x["ten"] for x in chon) + "."]
        if it:
            dong.append((f"{it} môn" if len(chon) > 1 else "Môn này") + " chỉ còn 1 chỗ, hủy rồi có thể không đăng ký lại được.")
        return PhanHoi("\n".join([tieu, *dong, "Mình chưa hủy gì. Bạn đồng ý thì mình mở trang đăng ký với các môn này đã bỏ tích, bạn xem lại rồi tự xác nhận."]), [], "xin_huy", 1.0,
                       the={"loai": "huy", "tieu_de": tieu, "dong": dong, "nut": f"Hủy {len(chon)} môn", "thoi": "Giữ lại", "huy": [x["ma_lop"] for x in chon]})

    @staticmethod
    def _khac_lich(s, cu: List[str], moi: List[str]) -> str:
        """"So với lịch trước: thêm Mô phỏng toán học; bỏ Tư tưởng Hồ Chí Minh." Rỗng nếu trước đó chưa có lịch hoặc không khác gì."""
        a, b = ({l.ma_hoc_phan: l for l in (s.get(LopHocPhan, m) for m in ds) if l} for ds in (cu, moi))
        if not a:
            return ""
        them, bo = [_ten(s, m) for m in b if m not in a], [_ten(s, m) for m in a if m not in b]
        doi = [f"{_ten(s, m)} sang nhóm {b[m].nhom}" for m in b if m in a and b[m].ma_lop != a[m].ma_lop]
        y = [f"{nhan} {', '.join(ds)}" for nhan, ds in (("thêm", them), ("bỏ", bo), ("đổi", doi)) if ds]
        return f"So với lịch trước: {'; '.join(y)}." if y else ""

    def _dung_lich(self, s, phien) -> PhanHoi:
        """Sinh viên bấm "Dùng lịch này": kiểm lại bằng luật rồi mới ghi thành lịch đang cân nhắc."""
        ds, phien.lich_cho, cu = list(phien.lich_cho), [], list(phien.lop_chon)
        lop = [l for l in (s.get(LopHocPhan, m) for m in ds) if l]
        if not lop:
            return PhanHoi("Chưa có lịch nào của Gemini để dùng. Bạn nhờ mình xếp thời khóa biểu trước nhé.", [NHAN_HANH_DONG["xep_thoi_khoa_bieu"]], "dung_lich", 1.0)
        if len(lop) != len(ds) or (len(lop) > 1 and not hop_le(kiem_tra_lua_chon(s, ds))) or any(l.si_so_toi_da <= l.da_dang_ky for l in lop):
            return PhanHoi("Lịch này không còn hợp lệ (có lớp vừa đầy hoặc trùng giờ), nên mình chưa dùng. Bạn nhờ xếp lại nhé.",
                           [NHAN_HANH_DONG["xep_thoi_khoa_bieu"]], "dung_lich", 1.0)
        mon = {l.ma_hoc_phan: s.get(HocPhan, l.ma_hoc_phan) for l in lop}
        phien.lop_chon, phien.co_dinh = ds, {l.ma_hoc_phan: l.nhom for l in lop if l.nhom}
        phien.mon_goi_y, phien.uu_tien = list(mon), lich_gemini.bac_uu_tien({m: h.loai_mon for m, h in mon.items()}, phien.mon_chua_dat)
        phien.lan_cuoi = {"loai": "tkb", "mon_khong_xep": [], "ds": list(mon), "lop": ds, "tranh": [list(x) for x in doc_lai(phien.tranh)]}
        phien.cho_hoi, phien.so_lan_hieu_sai = None, 0
        khac = self._khac_lich(s, cu, ds)
        return PhanHoi(f"Mình đã ghi nhận lịch này: {len(lop)} môn, {sum(h.so_tin_chi for h in mon.values())} TC. " + (khac + " " if khac else "") +
                       f"Muốn sửa tiếp, bạn nhắn ví dụ “bỏ {next(iter(mon.values())).ten_hoc_phan} khỏi lịch”.\n"
                       + CAU_CHUA_DANG_KY, [NUT_DANG_KY, NHAN_HANH_DONG["kiem_tra_lich"]], "dung_lich", 1.0, thong_tin={"khac": khac})

    def viet_bang_gemini(self, de, dung=None):
        """Gọi mạng, không đụng CSDL: chạy NGOÀI khóa. Trả (câu trả lời kèm dòng lưu ý, "") hoặc (None, "loi" | "sai").
        Không chặn cả câu: chỉ những ý NÓI SAI dữ liệu của trường (giờ, phòng, số chỗ, trùng lịch...) mới bị viết lại, rồi lược nếu vẫn sai."""
        loi, tot = None, None
        for _ in range(2):
            if de.can_lich:
                ra = self.agent.viet(vtl.CHI_DAN + lich_gemini.CHI_DAN_LICH, de.noi_dung(loi), lich_gemini.SCHEMA_LICH, lich_gemini.doc_dau_ra, dung)
            else:
                ra = self.agent.viet(vtl.CHI_DAN, de.noi_dung(loi), vtl.SCHEMA, vtl.doc_dau_ra, dung)
            if ra is None:
                break
            nguon, noi, *lich = ra
            loi_lich = []
            if lich and lich[0]:                                 # Gemini gửi danh sách lớp: máy kiểm, chốt, và bỏ phần chữ mà lưới lịch đã nói thay
                loi_lich, de.lich = lich_gemini.kiem(de, lich[0]), lich_gemini.chot(de, lich[0])
                noi = lich_gemini.don_chu(de, noi, de.lich) or "Mình xếp lịch theo yêu cầu của bạn."
            elif lich and lich_gemini.noi_da_xep(noi):           # nói "đã xếp" hoặc tả lịch bằng chữ mà không gửi lớp nào
                loi_lich = [lich_gemini.LOI_THIEU_LICH]
            loi = vtl.loi_nang(de, noi)
            tot = (nguon, noi, loi)
            if loi_lich:
                loi = loi_lich + loi
            if not loi:
                break
            self.agent.ghi_dem("viet_co_y_sai")
            log.warning("Câu Gemini viết có ý không khớp dữ liệu: %s", "; ".join(vtl.kem_doan(noi, loi))[:500])
        if tot is None:
            return None, "loi"
        nguon, noi, loi = tot
        bo = 0
        if de.lich and not de.lich.lop:                          # không lớp nào dùng được: coi như không có lịch
            de.lich = None
        khong_co_lich = de.can_lich and de.lich is None and lich_gemini.noi_da_xep(noi)
        if loi:
            noi, mon_bo = vtl.bo_lop_trung(de, noi)
            noi, bo = vtl.luoc_y_sai(de, noi)
            if mon_bo and noi:
                noi += f"\nMình đã bỏ {', '.join(mon_bo)} khỏi danh sách của Gemini vì trùng giờ với môn khác. Muốn có lịch đầy đủ, bạn nhắn “xếp thời khóa biểu”."
            self.agent.ghi_dem("viet_bi_luoc")
        if not noi and de.lich:
            noi = "Mình xếp lịch theo yêu cầu của bạn."
        if not noi:
            return None, "sai"
        self.agent.ghi_dem("viet_duoc")
        if khong_co_lich:
            noi += "\n" + lich_gemini.CAU_KHONG_CO_LICH
        return noi + "\n" + vtl.luu_y(de, noi, nguon, bo), ""

    @staticmethod
    def ghep_cau_viet(ph: PhanHoi, kqa, viet: Optional[str], ly_do: str, de=None) -> PhanHoi:
        cho_nut = ph.y_dinh == CAN_HOI_LAI and kqa.y_dinh in NHAN_HANH_DONG      # sinh viên đang khai thông tin mà bot chưa ghi: mời tự bấm
        if viet:
            noi, _, luu = viet.rpartition("\n")
            if de is not None and de.lich:                       # có lịch của Gemini: vẽ lưới này, không kèm lịch của bot để khỏi lẫn hai lịch
                return PhanHoi(f"{noi}\n\n{lich_gemini.viet(de, de.lich, de.tc_muon)}\n{luu}", [NUT_DANG_KY, lich_gemini.CAU_DUNG_LICH, NHAN_HANH_DONG["xep_thoi_khoa_bieu"]],
                               "xep_thoi_khoa_bieu", kqa.do_chac, thong_tin={"lich_gemini": [l.ma_lop for l in de.lich.lop]})
            if cho_nut:
                noi += f"\nNếu muốn mình ghi nhớ thông tin này, bạn bấm “{NHAN_HANH_DONG[kqa.y_dinh]}”."
            if ph.y_dinh in ("xep_thoi_khoa_bieu", "kiem_tra_lich", "goi_y_lo_trinh") or DAU_LOC_GIO in ph.noi_dung:
                noi += "\n\nKết quả hệ thống đã tính:\n" + ph.noi_dung            # phần do luật tính luôn còn nguyên
            return PhanHoi(noi + "\n" + luu, ph.goi_y, kqa.y_dinh, kqa.do_chac)
        if ph.y_dinh in ("gemini_khong_ro", CAN_HOI_LAI):
            ph.noi_dung = {"sai": "Câu Gemini viết sai dữ liệu của trường ở mọi ý, nên mình không hiển thị.",
                           "loi": "Mình chưa nhận được câu trả lời dùng được từ Gemini (lỗi mạng, quá tải hoặc hết lượt)."}.get(ly_do, "") \
                + " Bạn có thể gửi lại, hoặc hỏi cụ thể hơn, ví dụ nêu tên môn hoặc nhóm."
            ph.y_dinh, ph.can_hoi_lai = "gemini_khong_ro", False
        return ph

    @staticmethod
    def _nen_dung_faq(s, tt, kqa) -> bool:
        """Gemini hay chọn đúng mục FAQ nhưng ghi ý định là "tra lớp"/"thông tin môn" ("lớp đầy hết rồi thì làm sao"). Hai việc đó cần một môn
        cụ thể; câu không nhắc môn nào, hoặc chỉ nhắc môn điều kiện (GDQP, GDTC), thì câu FAQ mới là thứ trả lời được."""
        if kqa.y_dinh == "ngoai_pham_vi":
            return True
        mon = [s.get(HocPhan, m.ma_hoc_phan) for m in tt.mon if m.ma_hoc_phan]
        return kqa.y_dinh in ("hoi_lop_mo", "hoi_thong_tin_mon") and len(mon) == len(tt.mon) and all(h and h.loai_mon == "dieu_kien" for h in mon)

    @staticmethod
    def _gemini_khong_ro(phien: PhienChat, ly_do: str) -> PhanHoi:
        nhan = (phien.cho_hoi or {}).get("nhan") or MENU    # câu hỏi lại trước đó vẫn còn hiệu lực: giữ nguyên các nút của nó
        return PhanHoi(ly_do.strip(), list(nhan), "gemini_khong_ro", 0.0, True)

    # ------------------------------------------------------------ hỏi lại khi không chắc (conversational repair)
    def _hoi_lai(self, phien: PhienChat, kq, cau: str) -> PhanHoi:
        phien.so_lan_hieu_sai += 1
        ung = [y for y, _ in kq.top if y in NHAN_HANH_DONG][:3]
        for y in ("goi_y_lo_trinh", "xep_thoi_khoa_bieu", "hoi_lop_mo"):      # luôn đủ 3 lựa chọn dùng được
            if len(ung) >= 3:
                break
            if y not in ung and not (y == "hoi_ly_do"):
                ung.append(y)
        nhan = [NHAN_HANH_DONG[y] for y in ung]
        phien.cho_hoi = {"loai": "chon_y_dinh", "ung_vien": ung, "nhan": nhan, "cau_goc": cau}
        noi = "Mình chưa chắc hiểu đúng ý bạn. Bạn muốn:\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(nhan, 1))
        noi += "\n(Bạn bấm một nút, gõ số, hoặc diễn đạt lại câu hỏi nhé.)"
        chuyen = phien.so_lan_hieu_sai >= 3
        if chuyen:
            noi += "\n" + KHUYEN_PHONG_DAO_TAO
        return PhanHoi(noi, nhan, CAN_HOI_LAI, kq.do_tin_cay, True, chuyen)

    def _giai_quyet_cho(self, s, phien, cau, tt) -> Optional[PhanHoi]:
        """Xử lý câu trả lời cho câu hỏi đang chờ. Trả None nếu câu mới không liên quan (khi đó xử lý như câu thường)."""
        cho = phien.cho_hoi
        loai, so = cho.get("loai"), re.fullmatch(r"\s*(\d{1,2})\s*[.)]?\s*", cau)
        chon = int(so.group(1)) if so else None
        chuan = chuan_hoa(cau)
        tt_goc = rut_thong_tin(cho.get("cau_goc", ""), self.td) if cho.get("cau_goc") else ThongTin()
        y_goc = cho.get("y_dinh_goc")

        if loai == "chon_y_dinh":
            y = None
            if chon and 1 <= chon <= len(cho["ung_vien"]):
                y = cho["ung_vien"][chon - 1]
            elif chuan in CHIP_THANH_Y_DINH and CHIP_THANH_Y_DINH[chuan] in cho["ung_vien"]:
                y = CHIP_THANH_Y_DINH[chuan]
            if y:
                phien.cho_hoi, phien.so_lan_hieu_sai = None, 0
                return self._xong(phien, self._chay(s, phien, y, tt_goc, cho["cau_goc"]), y, 1.0, tt_goc)
            return None

        if loai == "chon_mon":
            ma = None
            if chon and 1 <= chon <= len(cho["ung_vien"]):
                ma = cho["ung_vien"][chon - 1]
            else:
                trung = [m for m in tt.ma_chac_chan() if m in cho["ung_vien"]]
                ma = trung[0] if trung else None
            if ma:
                for m in tt_goc.mon:
                    if m.do_chac == "mo_ho" and set(m.ung_vien) == set(cho["ung_vien"]):
                        m.ma_hoc_phan, m.do_chac, m.ung_vien = ma, "chinh_xac", []
                phien.cho_hoi = None
                return self._xong(phien, self._chay(s, phien, y_goc, tt_goc, cho["cau_goc"]), y_goc, 1.0, tt_goc)
            return None

        if loai == "chon_nhom":
            nhom = str(chon) if chon else (tt.nhom_roi[0] if tt.nhom_roi else None)
            if nhom:
                for m in tt_goc.mon:
                    if m.ma_hoc_phan == cho["ma"] and not m.nhom:
                        m.nhom = nhom
                phien.cho_hoi = None
                return self._xong(phien, self._chay(s, phien, y_goc, tt_goc, cho["cau_goc"]), y_goc, 1.0, tt_goc)
            return None

        if loai == "thieu_hoc_ky":
            hk = tt.hoc_ky or chon
            if hk and 1 <= hk <= HOC_KY_TOI_DA:
                phien.hoc_ky, phien.cho_hoi = hk, None
                ghi = self._cap_nhat_slot(phien, tt)                       # có thể đổi "năm 2 kỳ 1" thành học kỳ 3
                ph = self._chay(s, phien, y_goc, tt_goc, cho["cau_goc"])
                if ghi:
                    ph.noi_dung = "\n".join(ghi) + "\n" + ph.noi_dung
                return self._xong(phien, ph, y_goc, 1.0, tt_goc)
            return None

        if loai in ("thieu_mon", "them_lop"):
            if y_goc == "kiem_tra_lich" and not tt.mon and _RE_CHI_CO_SO.fullmatch(chuan):
                return self._nhom_cua_mon_nao(s, phien, _RE_CHI_CO_SO.fullmatch(chuan).group(1))
            if loai == "them_lop" and _RE_CAU_KHAC_VE_MON.search(chuan):
                return None                                 # "Vật lý 1 còn lớp nào không?" là câu hỏi mới, không phải tên môn thứ hai
            if tt.mon:
                phien.cho_hoi = None
                return self._xong(phien, self._chay(s, phien, y_goc, tt, cau), y_goc, 1.0, tt)
            return None

        if loai == "xac_nhan_tkb":
            ngan = len(chuan.split()) <= 5 and not (tt.mon or tt.hoc_ky or tt.khoa or tt.huong)
            if ngan and _KHONG.search(chuan) and not re.search(r"(?<!thoi) (?:khong|ko|k)$", chuan) and not _CO.search(chuan) and not re.search(r"khong phai|sai|nham", chuan):
                phien.cho_hoi = None
                return PhanHoi("Được nhé. Khi cần, bạn cứ nhờ mình xếp thời khóa biểu hoặc giải thích gợi ý.",
                               [NHAN_HANH_DONG["xep_thoi_khoa_bieu"], NHAN_HANH_DONG["hoi_ly_do"]], "tu_choi_tkb", 1.0)
            if ngan and _CO.search(chuan):
                phien.cho_hoi = None
                return self._xong(phien, self._chay(s, phien, "xep_thoi_khoa_bieu", ThongTin(), cau),
                                  "xep_thoi_khoa_bieu", 1.0)
            return None
        return None

    # ------------------------------------------------------------ cập nhật thông tin người dùng
    def _cap_nhat_slot(self, phien: PhienChat, tt: ThongTin) -> List[str]:
        truoc = (phien.khoa, phien.hoc_ky, phien.huong)
        ghi = self._ghi_slot(phien, tt)
        if (phien.khoa, phien.hoc_ky, phien.huong) != truoc:
            phien.mon_goi_y, phien.uu_tien = [], {}                       # gợi ý cũ tính theo hồ sơ cũ, không được đem đi xếp lịch nữa
        return ghi

    def _ghi_slot(self, phien: PhienChat, tt: ThongTin) -> List[str]:
        ghi = []
        if tt.khoa is not None:
            if KHOA_HOP_LE[0] <= tt.khoa <= KHOA_HOP_LE[1]:
                phien.khoa, phien.khoa_khac = tt.khoa, None
            else:
                phien.khoa_khac = tt.khoa
                ghi.append(f"Hiện mình chỉ hỗ trợ sinh viên các khóa {KHOA_HOP_LE[0]}–{KHOA_HOP_LE[1]} (khung 152 TC), "
                           f"nên mình chưa ghi nhận khóa {tt.khoa}.")
        if tt.hoc_ky is not None:
            if tt.nam and 1 <= tt.hoc_ky <= 2 and 1 <= tt.nam <= 4:
                # "năm 2 kỳ 1" = kỳ 1 của năm 2 = học kỳ 3 trong chương trình 8 học kỳ
                hk = 2 * (tt.nam - 1) + tt.hoc_ky
                if hk != tt.hoc_ky:
                    ghi.append(f"Mình hiểu “năm {tt.nam} kỳ {tt.hoc_ky}” là học kỳ {hk} của chương trình (8 học kỳ). "
                               f"Nếu không đúng, bạn nói lại giúp mình nhé.")
                phien.hoc_ky = hk
            elif 1 <= tt.hoc_ky <= HOC_KY_TOI_DA:
                phien.hoc_ky = tt.hoc_ky
            else:
                ghi.append(f"Học kỳ {tt.hoc_ky} nằm ngoài khoảng 1–{HOC_KY_TOI_DA} của chương trình, mình chưa ghi nhận.")
        if tt.huong:
            phien.huong = tt.huong
        elif phien.huong and phien.huong in tt.huong_bo:
            ghi.append(f"Mình đã bỏ hướng {phien.huong} khỏi thông tin của bạn. Khi chọn hướng mới (AI, SE, IoT, vi mạch, fintech), bạn nói mình biết nhé.")
            phien.huong = None
        if tt.nam is not None:
            phien.nam = tt.nam
        return ghi

    def _cap_nhat_trang_thai(self, s, phien, cau, tt, y_dinh) -> Dict[str, List[str]]:
        """Ghi nhận môn đạt/chưa đạt. Trả về {'dat': [...], 'chua_dat': [...]} những môn vừa cập nhật."""
        theo_mon = trang_thai_theo_mon(cau, tt)
        mac_dinh = {"khai_bao_mon_da_dat": "dat", "khai_bao_mon_chua_dat": "chua_dat"}.get(y_dinh)
        moi = {"dat": [], "chua_dat": []}
        for i, m in enumerate(tt.mon):
            if not m.ma_hoc_phan or m.do_chac == "mo_ho":
                continue
            st = theo_mon.get(i) or (None if theo_mon else mac_dinh)      # "rớt giải tích 1 thì học giải tích 2 được không": chỉ môn có nói rõ mới được ghi
            if st is None:
                continue
            for ds in (phien.mon_dat, phien.mon_chua_dat):
                if m.ma_hoc_phan in ds:
                    ds.remove(m.ma_hoc_phan)
            (phien.mon_dat if st == "dat" else phien.mon_chua_dat).append(m.ma_hoc_phan)
            if m.ma_hoc_phan not in moi[st]:
                moi[st].append(m.ma_hoc_phan)
            phien.mon_goi_y, phien.uu_tien = [], {}
        return moi

    # ------------------------------------------------------------ điều phối theo ý định
    def _chay(self, s, phien, y_dinh, tt: ThongTin, cau: str) -> PhanHoi:
        phien.cho_hoi = None
        ghi = self._cap_nhat_slot(phien, tt)
        co_trang_thai = y_dinh in ("khai_bao_mon_da_dat", "khai_bao_mon_chua_dat") or (
            y_dinh in ("khai_bao_thong_tin", "goi_y_lo_trinh", "hoi_tu_chon") and tt.mon and trang_thai_theo_mon(cau, tt))
        moi = self._cap_nhat_trang_thai(s, phien, cau, tt, y_dinh) if co_trang_thai else {"dat": [], "chua_dat": []}
        co_tc = y_dinh in ("khai_bao_thong_tin", "goi_y_lo_trinh", "hoi_tu_chon", "xep_thoi_khoa_bieu") and self._ghi_tin_chi(phien, cau)
        hoi_them = bool(_RE_HOI_GOI_Y.search(chuan_hoa(cau))) or co_tc
        tam = {
            "xa_giao": self._xa_giao, "ngoai_pham_vi": self._ngoai_pham_vi, "sua_loi": self._sua_loi,
            "khai_bao_thong_tin": self._khai_bao_thong_tin, "khai_bao_mon_da_dat": self._khai_bao_mon,
            "khai_bao_mon_chua_dat": self._khai_bao_mon, "goi_y_lo_trinh": self._goi_y, "xep_thoi_khoa_bieu": self._tkb,
            "kiem_tra_lich": self._kiem_tra, "hoi_lop_mo": self._lop_mo, "hoi_thong_tin_mon": self._thong_tin_mon,
            "hoi_tu_chon": self._tu_chon, "hoi_ly_do": self._ly_do,
        }.get(y_dinh)
        if tam is None:
            return self._ngoai_pham_vi(s, phien, tt, cau, y_dinh=y_dinh)
        ph = tam(s, phien, tt, cau, y_dinh=y_dinh, moi=moi, ghi=ghi)
        # vừa khai báo vừa hỏi ("mình khóa 2024 kỳ 3, nên học gì?") -> làm luôn việc được hỏi
        if y_dinh in ("khai_bao_thong_tin", "khai_bao_mon_da_dat", "khai_bao_mon_chua_dat") and hoi_them and phien.hoc_ky:
            sau = self._goi_y(s, phien, tt, cau, y_dinh="goi_y_lo_trinh", moi=moi, ghi=[])
            ph = PhanHoi(ph.noi_dung + "\n\n" + sau.noi_dung, sau.goi_y, "goi_y_lo_trinh")
        if y_dinh not in ("sua_loi", "xa_giao", "ngoai_pham_vi", "hoi_ly_do") and cau:
            phien.y_dinh_cuoi, phien.cau_cuoi = y_dinh, cau
        if ghi:
            ph.noi_dung = "\n".join(ghi) + "\n" + ph.noi_dung
        return ph

    @staticmethod
    def _ghi_tin_chi(phien, cau) -> bool:
        """"chỉ muốn học 10 tín" -> tc_muon = 10. "còn thiếu 10 tín", "đã tích lũy 60 tín" không phải số muốn học."""
        c = chuan_hoa(cau)
        m = _RE_TC.search(c)
        if not m or not 5 <= int(m.group(1)) <= 40 or _RE_TC_KHONG_PHAI_MUON.search(c):
            return False
        if phien.tc_muon != int(m.group(1)):
            phien.tc_muon, phien.mon_goi_y, phien.uu_tien = int(m.group(1)), [], {}
        return True

    def _hoi_hoc_ky(self, phien, y_dinh, cau, ly_do: str) -> PhanHoi:
        phien.cho_hoi = {"loai": "thieu_hoc_ky", "y_dinh_goc": y_dinh, "cau_goc": cau}
        return PhanHoi(f"{ly_do} Bạn đang học **kỳ mấy** (1–{HOC_KY_TOI_DA})?", [f"Mình đang học kỳ {k}" for k in (1, 3, 5)], "hoi_hoc_ky")

    def _hoi_mon_mo_ho(self, s, phien, y_dinh, tt, cau) -> Optional[PhanHoi]:
        mo_ho = tt.mo_ho()
        if not mo_ho:
            return None
        m = mo_ho[0]
        phien.cho_hoi = {"loai": "chon_mon", "y_dinh_goc": y_dinh, "cau_goc": cau, "ung_vien": m.ung_vien}
        ds = "\n".join(f"{i}. {_ten(s, x)} ({x})" for i, x in enumerate(m.ung_vien, 1))
        return PhanHoi(f"Câu bạn nhắc có thể là nhiều môn khác nhau, bạn muốn môn nào?\n{ds}",
                       [_ten(s, x) for x in m.ung_vien], "hoi_mon_mo_ho", can_hoi_lai=True)

    def _nhom_cua_mon_nao(self, s, phien, nhom: str) -> PhanHoi:
        """Đang chờ một môn để kiểm tra lịch mà người dùng chỉ gõ số nhóm: hỏi đúng chỗ thiếu, và mời đổi nhóm nếu môn vừa chọn có nhóm đó."""
        nut, noi = [], f"“Nhóm {nhom}” của môn nào vậy bạn? Bạn gõ cả tên môn nhé, ví dụ “Giải tích 1 nhóm {nhom}”."
        if len(phien.lop_chon) == 1:
            lop = s.get(LopHocPhan, phien.lop_chon[0])
            if lop and lop.nhom != nhom and any(l.nhom == nhom for l in lop_cua_mon(s, lop.ma_hoc_phan)["lop"]):
                nut = [f"{_ten(s, lop.ma_hoc_phan)} nhóm {nhom}"]
                noi += f" Nếu bạn muốn đổi {_ten(s, lop.ma_hoc_phan)} sang nhóm {nhom}, bấm nút bên dưới."
        return PhanHoi(noi, nut, "hoi_nhom_cua_mon", 1.0, True)          # giữ nguyên phien.cho_hoi: vẫn đang chờ tên môn

    def _hoi_nhom(self, s, phien, ma: str, cau: str, vua_liet_ke: bool = False) -> PhanHoi:
        phien.cho_hoi = {"loai": "chon_nhom", "y_dinh_goc": "kiem_tra_lich", "cau_goc": cau, "ma": ma}
        lop = lop_cua_mon(s, ma)["lop"]
        nut = [f"Nhóm {l.nhom}" for l in lop if l.nhom and l.si_so_toi_da > l.da_dang_ky][:12]
        if vua_liet_ke:                                                   # danh sách đang ở ngay trên màn hình, không lặp lại
            return PhanHoi(f"Bạn chọn nhóm nào của {_ten(s, ma)} trong danh sách trên? (Bấm nút hoặc gõ số nhóm, ví dụ “2”.)",
                           nut, "hoi_nhom", can_hoi_lai=True)
        return PhanHoi(f"{_ten(s, ma)} có nhiều nhóm, bạn chọn nhóm nào?\n{_liet_ke_nhom(s, ma)}\n(Bấm nút hoặc gõ số nhóm, ví dụ “2”.)",
                       nut, "hoi_nhom", can_hoi_lai=True)

    def _hoi_thieu_mon(self, phien, y_dinh, cau, cau_hoi: str) -> PhanHoi:
        phien.cho_hoi = {"loai": "thieu_mon", "y_dinh_goc": y_dinh, "cau_goc": cau}
        return PhanHoi(cau_hoi, [], "hoi_thieu_mon")

    # ------------------------------------------------------------ từng ý định
    def _xa_giao(self, s, phien, tt, cau, **kw) -> PhanHoi:
        c = chuan_hoa(cau)
        if re.search(r"cam on|thanks|thank", c):
            return PhanHoi("Không có gì! Cần gì thêm bạn cứ hỏi mình nhé.", MENU)
        if re.search(r"tam biet|bye|hen gap lai", c):
            return PhanHoi("Tạm biệt bạn! Chúc bạn đăng ký môn thuận lợi.", [])
        return PhanHoi("Chào bạn! Mình là trợ lý của Hệ thống đăng ký học cho sinh viên BCSE (khung 152 TC). "
                       "Mình có thể gợi ý môn theo lộ trình, xếp thời khóa biểu không trùng lịch, xem lớp đang mở và giải thích "
                       "vì sao mình gợi ý như vậy. Khi ưng lịch, bạn đăng ký ngay tại đây và tự bấm xác nhận.", MENU)

    def _ngoai_pham_vi(self, s, phien, tt, cau, y_dinh="ngoai_pham_vi", **kw) -> PhanHoi:
        if re.search(r"dang ky.*(giup|luon|ho|thay)|dang ky.*he thong", chuan_hoa(cau)):
            return PhanHoi(CACH_DANG_KY, MENU, "cach_dang_ky")
        return PhanHoi("Việc này nằm ngoài phạm vi của mình. Mình hỗ trợ đăng ký môn học: gợi ý môn theo lộ trình, "
                       "xếp thời khóa biểu, xem lớp mở, tư vấn môn tự chọn.", MENU)

    def _sua_loi(self, s, phien, tt, cau, **kw) -> PhanHoi:
        phien.so_lan_hieu_sai += 1
        y_cu, cau_cu = phien.y_dinh_cuoi, phien.cau_cuoi
        phien.cho_hoi = None
        if y_cu in ("goi_y_lo_trinh", "xep_thoi_khoa_bieu", "hoi_lop_mo", "kiem_tra_lich", "hoi_tu_chon", "hoi_thong_tin_mon") \
                and (tt.mon or tt.hoc_ky or tt.khoa or tt.huong):
            tt_cu = rut_thong_tin(cau_cu, self.td) if cau_cu else ThongTin()
            ph = self._chay(s, phien, y_cu, tt if tt.mon else tt_cu, cau_cu or cau)
            ph.noi_dung = "Xin lỗi, mình đã cập nhật lại theo ý bạn:\n" + ph.noi_dung
            return ph
        chuyen = phien.so_lan_hieu_sai >= 2
        noi = "Xin lỗi, mình hiểu chưa đúng ý bạn. Bạn muốn mình làm gì nhé?"
        if chuyen:
            noi += "\n" + KHUYEN_PHONG_DAO_TAO
        return PhanHoi(noi, [NHAN_HANH_DONG[k] for k in ("goi_y_lo_trinh", "xep_thoi_khoa_bieu", "hoi_lop_mo", "hoi_tu_chon")],
                       chuyen_nguoi=chuyen)

    def _khai_bao_thong_tin(self, s, phien, tt, cau, ghi=None, **kw) -> PhanHoi:
        cac = []
        if phien.khoa:
            cac.append(f"khóa {phien.khoa}")
        if phien.hoc_ky:
            cac.append(f"học kỳ {phien.hoc_ky}")
        if phien.huong:
            cac.append(f"hướng {phien.huong}")
        if phien.nam:
            cac.append(f"năm {phien.nam}")
        if not (tt.khoa or tt.hoc_ky or tt.huong or tt.nam or tt.huong_bo):
            return PhanHoi("Mình chưa thấy thông tin nào trong câu này. Bạn cho mình biết khóa, học kỳ hiện tại hoặc hướng "
                           "chuyên sâu nhé (ví dụ “khóa 2024, kỳ 3, hướng AI”).", [])
        if not cac:                                               # khóa / học kỳ vừa nói đều không dùng được: ghi đã nêu lý do, ở đây chỉ mời nói lại
            return PhanHoi(f"Bạn cho mình biết khóa ({KHOA_HOP_LE[0]}–{KHOA_HOP_LE[1]}) và học kỳ (1–{HOC_KY_TOI_DA}) nhé, ví dụ “khóa 2024, kỳ 3”." if ghi else
                           "Mình chưa có thông tin nào của bạn. Bạn cho mình biết khóa và học kỳ nhé, ví dụ “khóa 2024, kỳ 3”.", [], "khai_bao_thong_tin")
        noi = "Đã ghi nhận: " + ", ".join(cac) + "."
        k6 = re.search(r"(?<![a-z0-9])k([5-7]\d)(?![0-9])", chuan_hoa(cau))
        if k6 and not phien.khoa:
            noi += f" Mình chưa biết K{k6.group(1)} ứng với năm nhập học nào; bạn cho mình năm nhập học nhé, ví dụ “khóa 2023”."
        if phien.nam and not phien.hoc_ky and phien.nam <= 4:
            ky = (phien.nam * 2 - 1, phien.nam * 2)
            return PhanHoi(noi + f" Bạn đang ở kỳ {ky[0]} hay kỳ {ky[1]}?", [f"Mình đang học kỳ {k}" for k in ky], "khai_bao_thong_tin")
        return PhanHoi(noi, [NHAN_HANH_DONG["goi_y_lo_trinh"]] if phien.hoc_ky else [], "khai_bao_thong_tin")

    def _khai_bao_mon(self, s, phien, tt, cau, moi=None, y_dinh="", **kw) -> PhanHoi:
        hoi = self._hoi_mon_mo_ho(s, phien, y_dinh, tt, cau)
        if hoi:
            return hoi
        if not (moi["dat"] or moi["chua_dat"]):
            return self._hoi_thieu_mon(phien, y_dinh, cau, "Bạn cho mình biết tên hoặc mã môn nhé (ví dụ “Giải tích 1” hoặc CSE3004).")
        dong = ["Đã ghi nhận:"]
        if moi["dat"]:
            dong.append(f"- Đã đạt: {_danh_sach_ten(s, moi['dat'])}.")
        if moi["chua_dat"]:
            dong.append(f"- Chưa đạt: {_danh_sach_ten(s, moi['chua_dat'])}. Mình sẽ ưu tiên gợi ý học lại các môn này.")
        dong += self._mau_thuan(s, phien)
        return PhanHoi("\n".join(dong), [NHAN_HANH_DONG["goi_y_lo_trinh"]], y_dinh)

    def _mau_thuan(self, s, phien) -> List[str]:
        """Môn báo CHƯA ĐẠT mà theo lộ trình học ở kỳ hiện tại hoặc sau đó -> có thể học kỳ hiện tại đang khai sai."""
        if not phien.hoc_ky:
            return []
        ra = []
        for ma in phien.mon_chua_dat:
            hp = s.get(HocPhan, ma)
            if hp and hp.loai_mon == "bat_buoc" and hp.hoc_ky_khuyen_nghi and hp.hoc_ky_khuyen_nghi >= phien.hoc_ky:
                ra.append(f"Lưu ý: bạn báo chưa đạt {hp.ten_hoc_phan} (môn của học kỳ {hp.hoc_ky_khuyen_nghi}) nhưng đang ở "
                          f"học kỳ {phien.hoc_ky}. Nếu học kỳ hiện tại chưa đúng, bạn cho mình biết lại nhé "
                          f"(ví dụ “mình đang học kỳ 3”).")
        return ra

    def _lay_tu_van(self, s, phien):
        with sinh_vien_ao(s, phien) as ma:
            kq = tu_van(s, ma)
            ds_ma = [l.ma_hoc_phan for l in kq.loi_khuyen]
            tom = tom_tat_tu_van(kq)
        phien.mon_goi_y = ds_ma
        phien.uu_tien = {l.ma_hoc_phan: l.muc_uu_tien for l in kq.loi_khuyen}
        return kq, ds_ma, tom

    def _goi_y(self, s, phien, tt, cau, **kw) -> PhanHoi:
        if not phien.hoc_ky:
            return self._hoi_hoc_ky(phien, "goi_y_lo_trinh", cau, "Để gợi ý đúng lộ trình, mình cần biết thêm.")
        kq, ds_ma, tom = self._lay_tu_van(s, phien)
        phien.lan_cuoi = {"loai": "goi_y"}
        noi = tom
        if phien.tc_muon and kq.loi_khuyen:
            noi += "\n" + self._theo_tin_chi(s, phien, kq)
            ds_ma = phien.mon_goi_y
        mt = self._mau_thuan(s, phien)
        if mt:
            noi += "\n" + "\n".join(mt)
        if phien.hoc_ky > 1 and not phien.da_nhac_gia_dinh:
            phien.da_nhac_gia_dinh = True
            noi += (f"\nLưu ý: mình đang giả định bạn đã đạt các môn bắt buộc từ kỳ 1 đến kỳ {phien.hoc_ky - 1} "
                    "(trừ môn bạn đã báo chưa đạt). Nếu khác, bạn cứ nói, ví dụ “mình rớt giải tích 1”.")
        if ds_ma:
            noi += "\nBạn muốn mình xếp thời khóa biểu không trùng lịch cho các môn này không?"
            phien.cho_hoi = {"loai": "xac_nhan_tkb"}
        return PhanHoi(noi, [NHAN_HANH_DONG["xep_thoi_khoa_bieu"], NHAN_HANH_DONG["hoi_ly_do"]] if ds_ma else [], "goi_y_lo_trinh")

    def _theo_tin_chi(self, s, phien, kq) -> str:
        """Số TC chỉ là lời khuyên mềm: bắt buộc luôn đứng trước, tự chọn chỉ bổ sung cho đủ số TC bạn muốn (ưu tiên môn có lớp)."""
        muc = phien.tc_muon
        chinh = [l for l in kq.loi_khuyen if l.loai in ("hoc_lai", "hoc_bu", "theo_lo_trinh")]
        co_lop, khong_lop = [l for l in chinh if l.lop_con_cho], [l for l in chinh if not l.lop_con_cho]
        tc_hoc = sum(l.tin_chi for l in co_lop)                       # môn không có lớp thì kỳ này không học được, nên không tính vào mức
        mo = (f"kỳ này không đăng ký được {', '.join(l.ten_hoc_phan for l in khong_lop)} (chưa mở lớp hoặc đã đầy), nên phần bắt buộc còn {tc_hoc} TC. "
              if khong_lop else "")
        if tc_hoc > muc:
            return self._bot_mon(s, phien, co_lop, muc, tc_hoc, mo)
        tu_chon = [x for x in kq.loi_khuyen if x.loai == "tu_chon" and x.lop_con_cho]
        chon, xep_duoc = self._chon_tu_chon(s, phien, co_lop, tu_chon, muc - tc_hoc)
        tong = tc_hoc + sum(l.tin_chi for l in chon)
        phien.mon_goi_y = [l.ma_hoc_phan for l in chinh + chon]
        phien.uu_tien = {l.ma_hoc_phan: l.muc_uu_tien for l in chinh + chon}
        if not chon:
            return f"Về số tín chỉ: {mo}{'P' if mo else 'p'}hần bắt buộc theo lộ trình là {tc_hoc} TC, trong mức khoảng {muc} TC bạn muốn."
        ten = ", ".join(f"{l.ten_hoc_phan} ({l.tin_chi} TC, khối {l.bang_chung['khoi']})" for l in chon)
        noi = (f"Về số tín chỉ: {mo}{'Đ' if mo else 'đ'}ể đạt khoảng {muc} TC, bạn có thể thêm môn tự chọn đang có lớp: {ten} – tổng {tong} TC. ")
        if xep_duoc:
            noi += "Các môn này xếp được cùng nhau mà không trùng lịch. "
        if tong < muc:
            noi += f"Đây là mức gần {muc} TC nhất mà mình xếp được từ các môn gợi ý. "
        if muc >= kq.tc_lo_trinh_chuan + 6:
            noi += f"Lưu ý {muc} TC cao hơn nhiều so với lộ trình chuẩn của kỳ này ({kq.tc_lo_trinh_chuan} TC), bạn cân nhắc sức học. "
        return noi + "Đây chỉ là gợi ý, bạn chọn bớt hoặc thêm tùy sức học."

    @staticmethod
    def _chon_tu_chon(s, phien, co_lop, tu_chon, can: int):
        """Chọn môn tự chọn sao cho: xếp được lịch không trùng, sát số tín chỉ còn cần, không vượt phần còn thiếu của từng khối, ưu tiên đúng hướng
        rồi tới khối còn thiếu nhiều. Trả (danh sách, đã xác nhận không trùng lịch chưa)."""
        tu_chon, tranh, bb = tu_chon[:12], doc_lai(phien.tranh), [l.ma_hoc_phan for l in co_lop]
        nen = len(xep_thoi_khoa_bieu(s, bb, None, tranh).lop_da_xep) if bb else 0
        dung = lambda l: bool(l.bang_chung.get("huong_sinh_vien")) and l.bang_chung["huong_sinh_vien"] in l.bang_chung["huong_mon"]
        cac = []
        for n in range(1, len(tu_chon) + 1):
            for bo in itertools.combinations(tu_chon, n):
                tc, khoi = sum(l.tin_chi for l in bo), {}
                for l in bo:
                    khoi[l.bang_chung["khoi"]] = khoi.get(l.bang_chung["khoi"], 0) + l.tin_chi
                if tc <= can and all(v <= max(l.bang_chung["tc_con_thieu"] for l in bo if l.bang_chung["khoi"] == k) + 1 for k, v in khoi.items()):
                    cac.append((can - tc, -sum(map(dung, bo)), -sum(l.bang_chung["tc_con_thieu"] for l in bo) / n, n, bo))
        cac.sort(key=lambda x: x[:4])
        for x in cac[:80]:
            ma = [l.ma_hoc_phan for l in x[4]]
            if len(xep_thoi_khoa_bieu(s, bb + ma, None, tranh).lop_da_xep) == nen + len(ma):
                return list(x[4]), True
        chon, tong = [], 0                                    # không bộ nào xếp trọn được: lấy lần lượt như trước, và không khẳng định gì về lịch
        for l in tu_chon:
            if tong + l.tin_chi <= can:
                chon.append(l)
                tong += l.tin_chi
        return chon, False

    def _bot_mon(self, s, phien, co_lop, muc: int, tc_hoc: int, mo: str = "") -> str:
        """Môn bắt buộc đã vượt mức muốn học: nói nên giữ môn nào, để lại môn nào và vì sao. Giữ trước: học lại, học bù, rồi môn mà nhiều
        môn sau được khuyến nghị học sau nó. co_lop: các môn bắt buộc đang có lớp còn chỗ."""
        sau: Dict[str, List[str]] = {}
        for x in s.scalars(select(TienQuyetKhuyenNghi)):
            if x.ma_hoc_phan not in phien.mon_dat:
                sau.setdefault(x.ma_tien_quyet, []).append(x.ma_hoc_phan)
        giu, tong = [], 0
        for l in sorted(co_lop, key=lambda l: (l.muc_uu_tien, -len(sau.get(l.ma_hoc_phan, [])), l.ma_hoc_phan)):
            if tong + l.tin_chi <= muc:
                giu.append(l)
                tong += l.tin_chi
        de_lai = [l for l in co_lop if l not in giu]
        phien.mon_goi_y = [l.ma_hoc_phan for l in giu]
        phien.uu_tien = {l.ma_hoc_phan: l.muc_uu_tien for l in giu}
        dong = [f"{mo[:1].upper() + mo[1:]}Bạn muốn khoảng {muc} TC, còn riêng các môn bắt buộc theo lộ trình đã {tc_hoc} TC. "
                f"Nếu giữ mức {muc} TC, mình gợi ý học trước {tong} TC này:"]
        for l in giu:
            if l.loai in ("hoc_lai", "hoc_bu"):
                ly_do = "môn bắt buộc bạn chưa đạt, nên học lại sớm" if l.loai == "hoc_lai" else "môn bắt buộc của kỳ trước bạn chưa học"
            elif sau.get(l.ma_hoc_phan):
                ds = sau[l.ma_hoc_phan]
                ly_do = f"nên học trước {_danh_sach_ten(s, ds[:2])}" + (f" và {len(ds) - 2} môn khác" if len(ds) > 2 else "")
            else:
                ly_do = "môn bắt buộc của kỳ này"
            dong.append(f"- {l.ten_hoc_phan} ({l.tin_chi} TC): {ly_do}")
        if de_lai:
            dong.append("Môn để lại: " + ", ".join(f"{l.ten_hoc_phan} ({l.tin_chi} TC)" for l in de_lai)
                        + ". Đây vẫn là môn bắt buộc, nên bạn cần học bù ở kỳ sau.")
        ngang = [l for l in giu + de_lai if l.loai == "theo_lo_trinh" and not sau.get(l.ma_hoc_phan)]
        if any(l in giu for l in ngang) and any(l in de_lai for l in ngang):
            dong.append("Theo khung chương trình, các môn bắt buộc của kỳ này có mức ưu tiên như nhau, nên bạn đổi môn khác cũng được.")
        dong.append("Mình chỉ khuyến nghị; trường không giới hạn số tín chỉ.")
        return "\n".join(dong)

    def _mon_de_xep(self, s, phien):
        """Danh sách môn để xếp lịch, đúng với hồ sơ và số tín chỉ hiện tại."""
        if not phien.mon_goi_y:
            kq = self._lay_tu_van(s, phien)[0]
            if phien.tc_muon and kq.loi_khuyen:
                self._theo_tin_chi(s, phien, kq)
        return phien.mon_goi_y, phien.uu_tien

    @staticmethod
    def _ghi_gio(phien, cau) -> str:
        """Ghi điều kiện thời gian trong câu vào phiên. Trả câu cần nói thêm khi nghe thấy giờ mà không rõ ý, để không lẳng lặng bỏ qua."""
        g, c = doc_gio(cau), chuan_hoa(cau)
        chua = []
        if _RE_GIO_DONG_HO.search(c):
            chua.append("Dữ liệu lớp chỉ ghi tiết học, không ghi giờ đồng hồ, nên mình chưa áp dụng được điều kiện theo giờ. Bạn nói theo tiết hoặc buổi nhé, ví dụ “không học tiết 1–2”.")
        if _RE_SO_NGAY.search(c):
            chua.append("Mình chưa xếp được theo số ngày học mỗi tuần. Bạn có thể nêu ngày muốn nghỉ, ví dụ “tránh thứ 2 và thứ 6”.")
        if chua:
            return " ".join(chua)
        if g.xoa:
            phien.tranh = []
        elif g.tranh:
            them = re.search(r"(?<![a-z0-9])(?:them|cung|ca)(?![a-z0-9])", chuan_hoa(cau)) and phien.tranh
            phien.tranh = [list(x) for x in sorted(g.tranh | (set(doc_lai(phien.tranh)) if them else set()))]
        elif g.nhac:
            return (f"Bạn có nhắc {viet_gio(g.nhac)}, nhưng mình chưa rõ bạn muốn tránh hay chỉ học lúc đó nên chưa áp dụng. "
                    f"Bạn nói rõ giúp mình nhé, ví dụ “tránh {viet_gio(g.nhac)}” hoặc “chỉ học {viet_gio(g.nhac)}”.")
        return ""

    def _tkb(self, s, phien, tt, cau, **kw) -> PhanHoi:
        hoi = self._hoi_mon_mo_ho(s, phien, "xep_thoi_khoa_bieu", tt, cau)
        if hoi:
            return hoi
        chua_ro = self._ghi_gio(phien, cau)
        ds, uu = tt.ma_chac_chan(), None
        if not ds:
            if not phien.hoc_ky:
                return self._hoi_hoc_ky(phien, "xep_thoi_khoa_bieu", cau, "Mình sẽ xếp lịch cho các môn gợi ý của kỳ này.")
            ds, uu = self._mon_de_xep(s, phien)
        if not ds:
            return PhanHoi("Hiện không có môn nào để xếp. Bạn cho mình biết các môn muốn học nhé.", [NHAN_HANH_DONG["goi_y_lo_trinh"]])
        if not (phien.lan_cuoi or {}).get("loai") == "tkb":
            phien.co_dinh = {}
        phien.co_dinh.update({m.ma_hoc_phan: m.nhom for m in tt.mon if m.ma_hoc_phan and m.nhom})       # "xếp Giải tích 1 nhóm 2 và ...": giữ đúng nhóm đã nêu
        return self._xep(s, phien, ds, uu, chua_ro)

    def _xep(self, s, phien, ds, uu, chua_ro: str = "", dau: str = "", bo_lop=()) -> PhanHoi:
        """Xếp danh sách môn cho trước, ghi vào phiên và viết câu trả lời. dau: câu nói rõ vừa sửa gì so với lịch trước."""
        tranh = doc_lai(phien.tranh)
        phien.co_dinh = {m: n for m, n in phien.co_dinh.items() if m in ds}
        truoc = {l.ma_hoc_phan for l in (s.get(LopHocPhan, m) for m in phien.lop_chon) if l}
        tkb = xep_thoi_khoa_bieu(s, ds, uu, tranh, phien.co_dinh, bo_lop)
        if dau:
            nay = {s.get(LopHocPhan, m).ma_hoc_phan for m in tkb.lop_da_xep}
            mat = [m for m in ds if m in truoc and m not in nay]
            if mat:                                                          # sửa lịch làm rớt môn khác: phải nói ngay, không để lẫn trong danh sách
                dau += f" Vì trùng giờ, {_danh_sach_ten(s, mat)} không còn trong lịch."
                if any((h := s.get(HocPhan, m)) and h.loai_mon == "bat_buoc" for m in mat):
                    dau += " Trong đó có môn bắt buộc, bạn cân nhắc trước khi chọn."
        if dau:
            phien.mon_goi_y, phien.uu_tien = list(ds), dict(uu or {})        # lịch đã được sửa theo ý sinh viên: lần xếp sau giữ các môn này
        phien.lich_cho = []                                      # vừa có lịch mới của bot: "dùng lịch này" không còn chỉ lịch cũ của Gemini
        phien.lop_chon = list(tkb.lop_da_xep)
        phien.lan_cuoi = {"loai": "tkb", "mon_khong_xep": tkb.mon_khong_xep, "ds": ds, "lop": list(tkb.lop_da_xep),
                          "tranh": [list(x) for x in tranh]}
        noi = (dau + "\n" if dau else "") + viet_tkb(s, tkb)
        if tranh:
            noi += (f"\nMình đã tránh: {viet_gio(tranh)} (mình tính {QUY_UOC}). Đây là theo ý bạn, không phải quy định của trường; "
                    "muốn bỏ điều kiện này, bạn nhắn “buổi nào cũng được”.")
        if tkb.lop_da_xep:
            tc = sum(s.get(HocPhan, m).so_tin_chi for m in {s.get(LopHocPhan, x).ma_hoc_phan for x in tkb.lop_da_xep})
            noi += f"\nTổng: {tc} TC, {len(tkb.lop_da_xep)} môn."
            if phien.tc_muon and uu is not None:
                noi += f" Mình xếp theo mức khoảng {phien.tc_muon} TC bạn muốn học" + (f", hiện {'thấp' if tc < phien.tc_muon else 'cao'} hơn {abs(tc - phien.tc_muon)} TC." if abs(tc - phien.tc_muon) >= 2 else ".")
        if chua_ro:
            noi += "\n" + chua_ro
        if tkb.mon_khong_xep:
            noi += "\nBạn có thể hỏi “vì sao” để mình giải thích từng môn chưa xếp được."
        if any(m["ly_do"] == "het_cho" for m in tkb.mon_khong_xep):
            noi += "\n\n" + HUONG_DI_HET_CHO
        if tkb.lop_da_xep:
            noi += "\n" + CAU_CHUA_DANG_KY
        return PhanHoi(noi, [NUT_DANG_KY] * bool(tkb.lop_da_xep) + [NHAN_HANH_DONG["hoi_ly_do"], NHAN_HANH_DONG["kiem_tra_lich"]], "xep_thoi_khoa_bieu")

    def _chon_lop(self, s, phien, tt, cau):
        """Đổi các môn trong câu thành mã lớp. Trả (dict môn->mã lớp, ghi chú, câu hỏi nhóm nếu thiếu)."""
        chon: Dict[str, str] = {}
        ghi: List[str] = []
        for m in tt.mon:
            if not m.ma_hoc_phan or m.do_chac == "mo_ho":
                continue
            r = lop_cua_mon(s, m.ma_hoc_phan)
            ten = _ten(s, m.ma_hoc_phan)
            if not r["co_lop"]:
                ghi.append(f"- {ten}: {r['thong_bao'] or THONG_BAO_KHONG_LOP}")
                continue
            lop = r["lop"]
            if m.nhom:
                cand = [l for l in lop if l.nhom == m.nhom]
                if not cand:
                    ghi.append(f"- {ten} không có nhóm {m.nhom}. Các nhóm đang mở:\n{_liet_ke_nhom(s, m.ma_hoc_phan)}")
                    continue
                chon[m.ma_hoc_phan] = cand[0].ma_lop
            elif len(lop) == 1:
                chon[m.ma_hoc_phan] = lop[0].ma_lop
            else:
                return chon, ghi, self._hoi_nhom(s, phien, m.ma_hoc_phan, cau)
        return chon, ghi, None

    def _kiem_tra(self, s, phien, tt, cau, **kw) -> PhanHoi:
        hoi = self._hoi_mon_mo_ho(s, phien, "kiem_tra_lich", tt, cau)
        if hoi:
            return hoi
        ma = self._mon_vua_xem(phien)
        if ma and not tt.mon and len(phien.lop_chon) < 2:          # vừa xem lớp của một môn rồi hỏi trùng lịch: bắt đầu từ chính môn đó
            if len(lop_cua_mon(s, ma)["lop"]) > 1:
                return self._hoi_nhom(s, phien, ma, ma, vua_liet_ke=True)
            tt, cau = rut_thong_tin(ma, self.td), ma
        chon, ghi, hoi_nhom = self._chon_lop(s, phien, tt, cau)
        if hoi_nhom:
            return hoi_nhom
        hien_co = {s.get(LopHocPhan, m).ma_hoc_phan if s.get(LopHocPhan, m) else m: m for m in phien.lop_chon}
        hien_co.update(chon)
        ds = list(hien_co.values())
        phien.lop_chon = ds
        phien.lan_cuoi = {"loai": "kiem_tra", "ds": ds}
        mo_dau = ("\n".join(ghi) + "\n") if ghi else ""
        if len(ds) < 2:
            if not tt.mon and not ds:
                return self._hoi_thieu_mon(phien, "kiem_tra_lich", cau, "Bạn cho mình biết các môn (kèm nhóm nếu có) muốn kiểm tra nhé, "
                                           "ví dụ “Giải tích 1 nhóm 2 và Vật lý 1 nhóm 1”.")
            phien.cho_hoi = {"loai": "them_lop", "y_dinh_goc": "kiem_tra_lich", "cau_goc": cau}
            lop = s.get(LopHocPhan, ds[0]) if ds else None
            da_co = f"Đã chọn {_ten(s, lop.ma_hoc_phan)}, nhóm {lop.nhom or lop.ma_lop}: {_lich_cua_lop(lop)}. " if lop else ""
            return PhanHoi(mo_dau + da_co + "Để kiểm tra trùng lịch mình cần ít nhất hai lớp. Bạn gõ tên môn thứ hai nhé "
                           "(kèm nhóm nếu biết), ví dụ “Vật lý 1 nhóm 1”.", [], "kiem_tra_lich")
        kq = kiem_tra_lua_chon(s, ds)
        noi = mo_dau + tra_loi(kq)
        if not hop_le(kq):
            goi_y, het_lop, nut = [], False, []
            for k in kq:
                if k.ket_qua != VI_PHAM:
                    continue
                ma_doi = k.bang_chung["lop_b"]["ma_lop"] if k.ma_quy_tac == "RB-01" else \
                    (k.bang_chung["lop"]["ma_lop"] if k.ma_quy_tac == "RB-02" else None)
                if ma_doi:
                    lop_doi = s.get(LopHocPhan, ma_doi)
                    ten_mon = _ten(s, lop_doi.ma_hoc_phan)
                    thay = goi_y_lop_thay_the(s, ma_doi, [m for m in ds if m != ma_doi])[:3]
                    if not thay and k.ma_quy_tac == "RB-01":              # môn này hết cách đổi: thử đổi môn còn lại trước khi nói là bế tắc
                        ma_a = k.bang_chung["lop_a"]["ma_lop"]
                        thay_a = goi_y_lop_thay_the(s, ma_a, [m for m in ds if m != ma_a])[:3]
                        if thay_a:
                            thay, ten_mon = thay_a, _ten(s, s.get(LopHocPhan, ma_a).ma_hoc_phan)
                    if thay:
                        nut += [f"{ten_mon} nhóm {l.nhom}" for l in thay if l.nhom]
                        goi_y.append(f"Có thể đổi {ten_mon} sang: " +
                                     "; ".join(f"{nhan_lop(l.ma_hoc_phan, l.nhom, l.ma_lop)} ({_lich_cua_lop(l)})" for l in thay))
                    else:
                        khac = [x for x in lop_cua_mon(s, lop_doi.ma_hoc_phan)["lop"] if x.ma_lop != ma_doi]
                        if all(x.si_so_toi_da - x.da_dang_ky <= 0 for x in khac):
                            goi_y.append(f"Không còn lớp nào khác của {ten_mon} còn chỗ.")
                            het_lop = True
                        else:
                            goi_y.append(f"Các lớp khác của {ten_mon} còn chỗ nhưng đều trùng lịch với các lớp bạn đang chọn.")
            noi += ("\n" + "\n".join(goi_y)) if goi_y else ""
            if het_lop:
                noi += "\n\n" + HUONG_DI_HET_CHO
            if nut:                                                       # bấm nút là đổi nhóm và kiểm tra lại ngay
                phien.cho_hoi = {"loai": "them_lop", "y_dinh_goc": "kiem_tra_lich", "cau_goc": cau}
                return PhanHoi(noi, [*dict.fromkeys(nut)][:4] + [NHAN_HANH_DONG["hoi_ly_do"]], "kiem_tra_lich")
        return PhanHoi(noi, [NHAN_HANH_DONG["hoi_ly_do"]], "kiem_tra_lich")

    def _lop_mo(self, s, phien, tt, cau, **kw) -> PhanHoi:
        hoi = self._hoi_mon_mo_ho(s, phien, "hoi_lop_mo", tt, cau)
        if hoi:
            return hoi
        ds, g = tt.ma_chac_chan(), doc_gio(cau)
        khoang = g.nhac or g.chi
        if not ds and khoang:
            noi, ds = self._loc_theo_gio(s, phien, khoang, huong=tt.huong_ds)
            phien.lan_cuoi = {"loai": "lop_mo", "ds": ds}
            return PhanHoi(noi, [NHAN_HANH_DONG["kiem_tra_lich"], NHAN_HANH_DONG["goi_y_lo_trinh"]], "hoi_lop_mo")
        if not ds:
            return self._hoi_thieu_mon(phien, "hoi_lop_mo", cau, "Bạn muốn xem lớp của môn nào? (tên hoặc mã môn)")
        dong, het_cho, phong = [], False, bool(_RE_PHONG.search(chuan_hoa(cau)))
        for ma in ds:
            r = lop_cua_mon(s, ma)
            ten = _ten(s, ma)
            if not r["co_lop"]:
                dong.append(f"{ten} ({ma}): {dien_giai_khong_lop(r['thong_bao']) if r['thong_bao'] else THONG_BAO_KHONG_LOP}")
                continue
            lop, mo = r["lop"], f"kỳ này có {len(r['lop'])} lớp"
            nhom = [m.nhom for m in tt.mon if m.ma_hoc_phan == ma and m.nhom] or tt.nhom_roi
            if nhom:
                dung = [l for l in lop if l.nhom in nhom]
                mo = f"nhóm {', '.join(nhom)}" if dung else f"kỳ này không có nhóm {', '.join(nhom)}. Các lớp đang mở"
                lop = dung or lop
            elif khoang or g.tranh:
                dung = [l for l in lop if (cham(l, khoang) if khoang else not cham(l, g.tranh))]
                ten_gio = f"có buổi học vào {viet_gio(khoang)}" if khoang else f"không vướng {viet_gio(g.tranh)}"
                mo = f"có {len(dung)} lớp {ten_gio}" if dung else f"không có lớp nào {ten_gio}. Các lớp đang mở"
                lop = dung or lop
            if ma == "GDTC00" and not nhom:
                dong.append(f"{ten} ({ma}): kỳ này có {len(r['lop'])} lớp, mỗi mã lớp là một môn thể thao khác nhau. "
                            "Bạn cho mình biết môn thể thao bạn muốn nhé.")
                continue
            dong.append(f"{ten} ({ma}): {mo}:\n{_liet_ke_nhom(s, ma, lop=lop, phong=phong)}")
            if re.search(r"nhieu cho nhat|it cho nhat", chuan_hoa(cau)) and len(lop) > 1:
                cho = lambda l: l.si_so_toi_da - l.da_dang_ky
                it = "it cho" in chuan_hoa(cau)
                x = (min if it else max)([l for l in lop if cho(l) > 0] or lop, key=cho)
                dong.append(f"{'Ít' if it else 'Nhiều'} chỗ nhất là nhóm {x.nhom}, còn {max(0, cho(x))} chỗ.")
            if all(l.si_so_toi_da - l.da_dang_ky <= 0 for l in r["lop"]):
                het_cho = True
                dong.append(f"Tất cả lớp của {ten} đều đã đầy.")
        phien.lan_cuoi = {"loai": "lop_mo", "ds": ds}
        noi = "\n\n".join(dong)
        if het_cho:
            noi += "\n\n" + HUONG_DI_HET_CHO
        return PhanHoi(noi, [NHAN_HANH_DONG["kiem_tra_lich"]], "hoi_lop_mo")

    def _loc_theo_gio(self, s, phien, khoang, toi_da_khac: int = 10, huong=()):
        """Máy dò toàn bộ lớp: môn nào có lớp CÒN CHỖ mà có buổi học vào khoảng giờ được hỏi. Trả (câu trả lời, danh sách mã môn đã nêu).
        Môn trong gợi ý của sinh viên đứng trước; phần không liệt kê hết thì nói rõ còn bao nhiêu."""
        gio, goi_y, dat = viet_gio(khoang), [], set(phien.mon_dat)
        if phien.hoc_ky:
            with sinh_vien_ao(s, phien) as ma:
                from backend.tu_van.tu_van import loi_khuyen
                goi_y = [x.ma_hoc_phan for x in loi_khuyen(s, ma)]
                dat |= set(s.scalars(select(SinhVienMon.ma_hoc_phan).where(SinhVienMon.ma_sv == ma, SinhVienMon.trang_thai == "dat")))
        co: Dict[str, list] = {}
        cua_huong = set(s.scalars(select(HocPhanHuong.ma_hoc_phan).where(HocPhanHuong.huong.in_(list(huong))))) if huong else None
        if huong:
            gio += f" của hướng {'/'.join(huong)}"
        for h in s.scalars(select(HocPhan)):
            if cua_huong is not None and h.ma_hoc_phan not in cua_huong:
                continue
            lop = [l for l in lop_cua_mon(s, h.ma_hoc_phan)["lop"] if l.si_so_toi_da > l.da_dang_ky and cham(l, khoang)]
            if lop and h.ma_hoc_phan not in dat:
                co[h.ma_hoc_phan] = lop
        if not co:
            return f"Kỳ này không có môn nào còn chỗ mà có lớp vào {gio}" + (", ngoài các môn bạn đã đạt." if dat else "."), []

        def dong(ma):
            lop = co[ma]
            return f"- {_ten(s, ma)} ({ma}): " + " | ".join(f"{l.ma_lop.split()[0] + ' ' if ma == 'GDTC00' else ''}nhóm {l.nhom}: {_lich_cua_lop(l)} (còn {l.si_so_toi_da - l.da_dang_ky} chỗ)" for l in lop[:3]) \
                + (f" | và {len(lop) - 3} lớp khác" if len(lop) > 3 else "")
        ky = lambda m: (s.get(HocPhan, m).hoc_ky_khuyen_nghi or s.get(HocPhan, m).hoc_ky_tu or 9)
        cua_ban = [m for m in goi_y if m in co]
        khac = sorted((m for m in co if m not in cua_ban), key=lambda m: (abs(ky(m) - (phien.hoc_ky or 1)), m))
        ra = [f"{DAU_LOC_GIO}{gio}:"]
        if cua_ban:
            ra += ["Trong gợi ý kỳ này của bạn:", *map(dong, cua_ban)]
        elif phien.hoc_ky:
            ra.append("Không có môn nào trong gợi ý kỳ này của bạn học vào giờ đó.")
        if khac:
            ra += ["Môn khác trong khung chương trình:" if phien.hoc_ky else "Trong khung chương trình:", *map(dong, khac[:toi_da_khac])]
            if len(khac) > toi_da_khac:
                ra.append(f"Còn {len(khac) - toi_da_khac} môn khác chưa liệt kê; bạn nêu rõ thứ hoặc buổi để mình lọc hẹp hơn.")
        if dat:
            ra.append("Mình đã bỏ qua các môn bạn đã đạt (hoặc được giả định là đã đạt ở các kỳ trước).")
        return "\n".join(ra), (cua_ban + khac[:toi_da_khac])

    def _thong_tin_mon(self, s, phien, tt, cau, **kw) -> PhanHoi:
        hoi = self._hoi_mon_mo_ho(s, phien, "hoi_thong_tin_mon", tt, cau)
        if hoi:
            return hoi
        ds = tt.ma_chac_chan()
        if not ds:
            return self._hoi_thieu_mon(phien, "hoi_thong_tin_mon", cau, "Bạn muốn hỏi về môn nào? (tên hoặc mã môn)")
        dong = []
        for ma in ds:
            hp = s.get(HocPhan, ma)
            if hp.loai_mon == "bat_buoc":
                loai = f"môn bắt buộc, học kỳ khuyến nghị {hp.hoc_ky_khuyen_nghi}" if hp.hoc_ky_khuyen_nghi else "môn bắt buộc"
            elif hp.loai_mon == "tu_chon":
                loai = "môn tự chọn" + (f", khung xếp từ học kỳ {hp.hoc_ky_tu}" if hp.hoc_ky_tu else "")
            else:
                loai = "môn điều kiện tốt nghiệp (không tính vào 152 TC)"
            huong = sorted(h.huong for h in s.scalars(select(HocPhanHuong).where(HocPhanHuong.ma_hoc_phan == ma)))
            tq = [x.ma_tien_quyet for x in s.scalars(select(TienQuyetKhuyenNghi).where(TienQuyetKhuyenNghi.ma_hoc_phan == ma))]
            cau_tl = f"{hp.ten_hoc_phan} ({ma}): {hp.so_tin_chi} TC, khối {hp.khoi_m}, {loai}"
            if huong:
                cau_tl += f", thuộc hướng {'/'.join(huong)}"
            cau_tl += "."
            if tq:
                cau_tl += f" Khuyến nghị học trước: {_danh_sach_ten(s, tq)} (không bắt buộc)."
            elif _RE_HOC_TRUOC.search(chuan_hoa(cau)):
                cau_tl += " Khung chương trình không ghi môn nào nên học trước môn này, và trường không có môn tiên quyết bắt buộc."
            dong.append(cau_tl)
        phien.lan_cuoi = {"loai": "thong_tin_mon", "ds": ds}
        return PhanHoi("\n".join(dong), [NHAN_HANH_DONG["hoi_lop_mo"]], "hoi_thong_tin_mon")

    def _tu_chon(self, s, phien, tt, cau, **kw) -> PhanHoi:
        huong = tt.huong or phien.huong
        if tt.huong_ds and not (tt.khoa or tt.hoc_ky or tt.nam):      # câu hỏi thẳng về môn của một hướng: liệt kê đúng các môn đó
            cac = [self._mon_cua_huong(s, phien, h) for h in tt.huong_ds[:3]]        # hỏi nhiều hướng ("so sánh AI và SE"): trả lời đủ từng hướng
            return PhanHoi("\n\n".join(x.noi_dung for x in cac), cac[0].goi_y, "hoi_tu_chon")
        if not phien.hoc_ky:
            return self._hoi_hoc_ky(phien, "hoi_tu_chon", cau, "Để tính số tín chỉ tự chọn còn thiếu, mình cần biết thêm.")
        with sinh_vien_ao(s, phien) as ma:
            from backend.tu_van.tu_van import ghi_chu_huong, loi_khuyen
            ds = [x for x in loi_khuyen(s, ma) if x.ma_quy_tac == "KN-04"]
            ghi_chu = ghi_chu_huong(s, ma)
        if not ds:
            return PhanHoi("Theo thông tin hiện có, mình không còn môn tự chọn nào cần gợi ý thêm.", [])
        thieu = {}
        for x in ds:
            thieu[x.bang_chung["khoi"]] = x.bang_chung["tc_con_thieu"]
        dong = ["Tín chỉ tự chọn còn thiếu: " + ", ".join(f"{k} còn {v} TC" for k, v in sorted(thieu.items())) + "."]
        if not huong:
            dong.append("Bạn chưa cho mình biết hướng chuyên sâu nên mình gợi ý chung; bạn nói hướng (AI, SE, IoT, vi mạch, fintech) để mình lọc.")
        dong += [f"{i}. {viet_loi_khuyen(x)}" for i, x in enumerate(ds[:6], 1)]
        if ghi_chu:
            dong.append(ghi_chu)
        phien.lan_cuoi = {"loai": "goi_y"}
        return PhanHoi("\n".join(dong), [NHAN_HANH_DONG["hoi_ly_do"]], "hoi_tu_chon")

    def _mon_cua_huong(self, s, phien, huong: str) -> PhanHoi:
        """Toàn bộ môn của một hướng theo học kỳ của khung, kèm việc nên làm ở kỳ hiện tại (nếu biết)."""
        ds = list(s.scalars(select(HocPhan).join(HocPhanHuong, HocPhanHuong.ma_hoc_phan == HocPhan.ma_hoc_phan)
                            .where(HocPhanHuong.huong == huong).order_by(HocPhan.hoc_ky_tu, HocPhan.la_cot_loi.desc(), HocPhan.ma_hoc_phan)))
        cac_lop = {h.ma_hoc_phan: lop_cua_mon(s, h.ma_hoc_phan)["lop"] for h in ds}
        co_lop = {m for m, ls in cac_lop.items() if any(l.si_so_toi_da > l.da_dang_ky for l in ls)}
        tinh_trang = lambda m: "" if m in co_lop else (", lớp kỳ này đã đầy" if cac_lop[m] else ", kỳ này chưa có lớp")
        ds = [h for h in ds if h.ma_hoc_phan not in phien.mon_dat]
        phien.lan_cuoi = {"loai": "thong_tin_mon", "ds": [h.ma_hoc_phan for h in ds]}
        if not ds:
            return PhanHoi(f"Theo thông tin bạn đã khai, bạn đã học hết các môn của hướng {huong}.", [NHAN_HANH_DONG["goi_y_lo_trinh"]], "hoi_tu_chon")
        dong = [f"Các môn tự chọn của hướng {huong} trong khung 152 TC (★ là môn cốt lõi):"]
        for ky in sorted({h.hoc_ky_tu for h in ds}):
            dong.append(f"- Học kỳ {ky}: " + ", ".join(
                f"{'★ ' if h.la_cot_loi else ''}{h.ten_hoc_phan} ({h.so_tin_chi} TC{tinh_trang(h.ma_hoc_phan)})"
                for h in ds if h.hoc_ky_tu == ky))
        hk = phien.hoc_ky
        if hk:
            ngay = [h for h in ds if h.hoc_ky_tu <= hk and h.ma_hoc_phan in co_lop]
            if ngay:
                dong.append(f"Ở học kỳ {hk}, bạn có thể chọn: {', '.join(h.ten_hoc_phan for h in ngay)} (đang có lớp còn chỗ).")
            else:
                som = min(h.hoc_ky_tu for h in ds)
                dong.append(f"Bạn đang ở học kỳ {hk}, " + (f"khung xếp môn đầu tiên của hướng này ở học kỳ {som}, nên kỳ này bạn cứ ưu tiên các môn bắt buộc."
                                                           if som > hk else "các môn đến lượt chưa có lớp còn chỗ trong kỳ này."))
            ma = [h.ma_hoc_phan for h in ds]
            nen = list(dict.fromkeys(x.ma_tien_quyet for x in s.scalars(select(TienQuyetKhuyenNghi).where(TienQuyetKhuyenNghi.ma_hoc_phan.in_(ma)))
                                     if x.ma_tien_quyet not in ma and x.ma_tien_quyet not in phien.mon_dat))
            nen = [m for m in nen if (hp := s.get(HocPhan, m)) and (m in phien.mon_chua_dat or (hp.hoc_ky_khuyen_nghi or hp.hoc_ky_tu or 0) >= hk)]
            if nen:
                dong.append(f"Để chuẩn bị, bạn nên học trước: {_danh_sach_ten(s, nen)} (khuyến nghị, không bắt buộc).")
        can = s.scalar(select(QuyTacTuChon.tc_can_dat).where(QuyTacTuChon.khoi_m == "M5")) or 0
        m5 = sum(h.so_tin_chi for h in s.scalars(select(HocPhan).join(HocPhanHuong, HocPhanHuong.ma_hoc_phan == HocPhan.ma_hoc_phan)
                                                 .where(HocPhanHuong.huong == huong, HocPhan.khoi_m == "M5")))
        if m5 < can:
            dong.append(f"Lưu ý: hướng {huong} chỉ có {m5} TC trong khối M5 (cần {can} TC), nên bạn vẫn phải chọn thêm môn của hướng khác.")
        return PhanHoi("\n".join(dong), [NHAN_HANH_DONG["goi_y_lo_trinh"], NHAN_HANH_DONG["hoi_lop_mo"]], "hoi_tu_chon")

    # ------------------------------------------------------------ giải thích (XAI)
    def _ly_do(self, s, phien, tt, cau, **kw) -> PhanHoi:
        cu = phien.lan_cuoi or {}
        loai = cu.get("loai")
        phien.lan_cuoi = dict(cu)                                # giữ nguyên để hỏi "vì sao" nhiều lần
        hoi_ma = tt.ma_chac_chan()
        if loai == "tkb" and hoi_ma and not re.search(r"goi y|nen hoc", chuan_hoa(cau)):
            khong = {m["ma_hoc_phan"]: m for m in cu.get("mon_khong_xep", [])}
            xep_roi = {l.ma_hoc_phan: l for l in (s.get(LopHocPhan, x) for x in cu.get("lop", [])) if l}
            hoi_xep = re.search(r"(?<![a-z0-9])(?:khong|chua|xep|lich)(?![a-z0-9])", chuan_hoa(cau))
            if any(m in khong or (hoi_xep and m in xep_roi) for m in hoi_ma):
                return PhanHoi("\n\n".join(self._vi_sao_khong_xep(s, khong[m], cu) if m in khong else
                                           f"{_ten(s, m)} đã có trong lịch vừa xếp:\n{_dong_lop(xep_roi[m])}\nĐây là lớp còn chỗ và không trùng với các lớp khác trong lịch."
                                           for m in hoi_ma if m in khong or m in xep_roi),
                               [NHAN_HANH_DONG["xep_thoi_khoa_bieu"]], "hoi_ly_do")
        if hoi_ma and re.search(r"(?<![a-z0-9])(?:khong|chua|ko) (?:co|mo|thay)(?![a-z0-9])", chuan_hoa(cau)) \
                and (not cu or any(not lop_cua_mon(s, m)["lop"] for m in hoi_ma)):          # "sao kỳ này không có Giải tích 2?"
            ph = self._lop_mo(s, phien, tt, cau)
            ph.noi_dung += "\nCăn cứ: danh sách lớp mở kỳ này của trường."
            return replace(ph, y_dinh="hoi_ly_do")
        if (loai == "goi_y" or (loai == "tkb" and hoi_ma)) and phien.hoc_ky:    # hỏi riêng về một môn thì giải thích lời khuyên của môn đó
            with sinh_vien_ao(s, phien) as ma:
                from backend.tu_van.tu_van import loi_khuyen
                ds = loi_khuyen(s, ma)
                ten_loi = {x.ma_hoc_phan: x for x in ds}
                dong = []
                if hoi_ma:
                    for m in hoi_ma:
                        if m in ten_loi:
                            x = ten_loi[m]
                            dong.append(f"{viet_loi_khuyen(x)}\n  Căn cứ: {x.nguon_quy_tac} (độ chắc chắn: {x.muc_do_chac_chan}).")
                        else:
                            dong.append(self._vi_sao_khong_goi_y(s, phien, m))
                else:
                    dong.append("Mình giải thích từng gợi ý:")
                    for i, x in enumerate(ds[:6], 1):
                        dong.append(f"{i}. {viet_loi_khuyen(x, gon=True)}")
                    nguon = sorted({x.nguon_quy_tac for x in ds[:6]})
                    dong.append("Căn cứ: " + "; ".join(nguon) + ".")
                    khong_lop = [x for x in ds if not x.lop_con_cho and x.thong_bao]
                    if khong_lop:
                        ten = ", ".join(x.ten_hoc_phan for x in khong_lop[:6]) + (f" và {len(khong_lop) - 6} môn khác" if len(khong_lop) > 6 else "")
                        dong.append(f"Về lớp học: {ten} – {dien_giai_khong_lop(khong_lop[0].thong_bao)}")
                    if len(ds) > 6:
                        dong.append(f"(còn {len(ds) - 6} gợi ý khác; bạn hỏi tên môn cụ thể để mình giải thích riêng.)")
            return PhanHoi("\n".join(dong), [NHAN_HANH_DONG["xep_thoi_khoa_bieu"]], "hoi_ly_do")
        if loai == "kiem_tra" and cu.get("ds"):
            kq = kiem_tra_lua_chon(s, cu["ds"])
            nguon = sorted({k.nguon_quy_tac for k in kq})
            return PhanHoi(tra_loi(kq) + "\nCăn cứ: " + "; ".join(nguon) + ".", [], "hoi_ly_do")
        if loai == "tkb":
            dong = ["Mình chọn tổ hợp lớp xếp được NHIỀU môn nhất mà không trùng lịch và đều còn chỗ; khi nhiều cách ngang nhau thì "
                    "ưu tiên môn học lại, rồi học bù, rồi môn theo lộ trình."]
            for m in cu.get("mon_khong_xep", []):
                dong.append(f"- {_ten(s, m['ma_hoc_phan'])} chưa xếp được: {_ma_thanh_ten(s, dien_giai_khong_lop(m['chi_tiet']))}")
            if cu.get("tranh"):
                dong.append(f"Mình bỏ qua các lớp rơi vào {viet_gio(doc_lai(cu['tranh']))} theo ý bạn.")
            dong.append("Căn cứ: lịch học và sĩ số trong dữ liệu lớp mở kỳ này (hai lớp không được trùng giờ, lớp đủ sĩ số thì không đăng ký thêm).")
            return PhanHoi("\n".join(dong), [], "hoi_ly_do")
        return PhanHoi("Mình chưa đưa ra gợi ý hay kết quả kiểm tra nào để giải thích. Bạn thử nhờ mình gợi ý môn hoặc kiểm tra lịch trước nhé.",
                       [NHAN_HANH_DONG["goi_y_lo_trinh"], NHAN_HANH_DONG["kiem_tra_lich"]], "hoi_ly_do")

    def _vi_sao_khong_xep(self, s, m: dict, cu: dict) -> str:
        """Nêu từng lớp còn chỗ của môn và nó vướng đúng lớp nào, giờ nào trong lịch vừa xếp."""
        ma, tranh = m["ma_hoc_phan"], doc_lai(cu.get("tranh"))
        ten = _ten(s, ma)
        con = [l for l in lop_cua_mon(s, ma)["lop"] if l.si_so_toi_da > l.da_dang_ky]
        if not con:
            return f"{ten} chưa xếp được: {dien_giai_khong_lop(m['chi_tiet'])}\nCăn cứ: danh sách lớp mở và sĩ số kỳ này."
        da_xep = [l for l in (s.get(LopHocPhan, x) for x in cu.get("lop", [])) if l]
        dong, vuong = [f"{ten} chưa xếp được vì không còn lớp nào phù hợp với lịch vừa xếp:"], []
        for l in con[:8]:
            ly_do = []
            for x in da_xep:
                giao = buoi_trung_nhau(l, x)
                if giao:
                    ly_do.append(f"trùng với {_ten(s, x.ma_hoc_phan)} nhóm {x.nhom} ({_lich_cua_lop(x)})")
                    vuong.append(x.ma_hoc_phan)
            if cham(l, tranh):
                ly_do.append(f"rơi vào giờ bạn muốn tránh ({viet_gio(tranh)})")
            dong.append(f"- Nhóm {l.nhom} ({_lich_cua_lop(l)}): {'; '.join(ly_do) or 'không ghép được với các lớp đã chọn'}")
        if len(con) > 8:
            dong.append(f"- … và {len(con) - 8} lớp khác cũng không ghép được")
        cach = []
        if vuong:
            cach.append(f"bỏ {' hoặc '.join(_ten(s, x) for x in list(dict.fromkeys(vuong))[:3])} khỏi kỳ này")
        if any(cham(l, tranh) for l in con):
            cach.append("bỏ điều kiện giờ học (nhắn “buổi nào cũng được”)")
        if cach:
            dong.append(f"Nếu muốn học {ten} trong kỳ này, bạn có thể thử " + ", hoặc ".join(cach) + ". Mình xếp theo cách được nhiều môn nhất, ưu tiên học lại, học bù và môn theo lộ trình.")
        dong.append("Căn cứ: hai lớp trùng giờ thì không học cùng được (RB-01), theo lịch lớp mở kỳ này.")
        return "\n".join(dong)

    def _vi_sao_khong_goi_y(self, s, phien, ma) -> str:
        hp = s.get(HocPhan, ma)
        hk = phien.hoc_ky
        if ma in phien.mon_dat:
            ly_do = "bạn đã báo là đã đạt môn này"
        elif hp.loai_mon == "bat_buoc" and hp.hoc_ky_khuyen_nghi and hp.hoc_ky_khuyen_nghi > hk:
            ly_do = f"đây là môn bắt buộc của học kỳ {hp.hoc_ky_khuyen_nghi}, chưa đến lượt theo lộ trình (bạn đang học kỳ {hk})"
        elif hp.loai_mon == "tu_chon":
            huong = [h.huong for h in s.scalars(select(HocPhanHuong).where(HocPhanHuong.ma_hoc_phan == ma))]
            if phien.huong and huong and phien.huong not in huong:
                ly_do = (f"môn này thuộc hướng {'/'.join(huong)}, khác hướng {phien.huong} bạn đang theo; "
                         "bạn vẫn có thể chọn nếu cần đủ tín chỉ")
            elif hp.hoc_ky_tu and hp.hoc_ky_tu > hk:
                ly_do = f"môn này chỉ mở từ học kỳ {hp.hoc_ky_tu}"
            else:
                ly_do = "khối tự chọn này đã đủ tín chỉ, hoặc mình đã gợi ý đủ số tín chỉ tối đa cho một kỳ"
        else:
            ly_do = "theo lộ trình thì môn này chưa cần học ở kỳ này"
        return f"{hp.ten_hoc_phan} không nằm trong gợi ý vì {ly_do}. Căn cứ: Khung chương trình 152 TC (PDF)."
