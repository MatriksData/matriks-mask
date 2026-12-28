"""Türkiye adresleri: çapa tabanlı genişletme."""

from __future__ import annotations

import bisect
import re

from .. import data
from ..text_utils import fold_key, fre, is_capitalized
from .base import AnalysisContext, Recognizer, Span

_L = "A-Za-zÇĞİÖŞÜçğıöşüÂÎÛâîû"
_APOS_SPLIT = re.compile(r"['’]")
_TOKEN_RE = re.compile(rf"[{_L}0-9]+(?:['’][{_L}]+)?|[/:\-,.()]")

# casefolded metinde aranır; (?![harf]) ile "Katılım", "Mahalle baskısı" dışlanır
_ANCHOR_BODY = (
    r"(?<![a-zçğıöşü0-9])(?:"
    r"(?P<mah>mahallesi|mah\.|mah(?=\s)|mh\.)"
    r"|(?P<sok>sokak|sokağı|sok\.|sk\.)"
    r"|(?P<cad>caddesi|cad\.|cd\.)"
    r"|(?P<blv>bulvarı|bulvar|blv\.|bulv\.|bulv(?=\s))"
    r"|(?P<kirsal>köyü|kyü\.|kyü(?=\s)|mevkii|mvk\.|beldesi|kasabası|yaylası)"
    r"|(?P<apt>apartmanı|apartman|apt\.|apt(?=\s))"
    r"|(?P<site>sitesi|blok|blokları|plaza|residence|rezidans|konutları|evleri)"
    # kapı numarası harfli olabilir: "No:12A", "NO:3C2-7"
    r"|(?P<no>no(?:[ \t]{0,3}[:.])?[ \t]{0,5}[0-9]+(?:[a-z][0-9]{0,3})?(?:[ \t]?[/\-][ \t]?[0-9a-z]{1,3})?(?![0-9]))"
    r"|(?P<daire>daire(?:[ \t]{0,3}[:.])?[ \t]{0,5}[0-9]+|d[ \t]?[:.][ \t]*[0-9]+)"
    r"|(?P<kat>kat(?:[ \t]{0,3}[:.])?[ \t]{0,5}[0-9]+|k[ \t]?[:.][ \t]*[0-9]+)"
    r"|(?P<pk>posta kodu(?:[ \t]{0,3}[:.])?[ \t]{0,5}[0-9]{5}|p\.?k\.?(?:[ \t]{0,3}[:.])?[ \t]{0,5}[0-9]{5})"
    r")"
)
_ANCHOR_RE = fre(_ANCHOR_BODY + r"(?![a-zçğıöşü])")
# rakamla biten çapaya boşluksuz yapışmış sözcük ("D:4ÇAYIROVA"); sözcüğün il/ilçe/semt olduğu kodda doğrulanır
_GLUED_ANCHOR_RE = fre(_ANCHOR_BODY + r"(?<=[0-9])(?=[a-zçğıöşü]{3})")
_GLUED_TAIL_RE = fre(r"[a-zçğıöşü]+")
# etiketli adres alanı ("Adres: …", "Adres<TAB>…", "Teslimat adresi = …"): etiket satırın ya da hücrenin ilk sözcüğü
# olmalı ("E-posta adresi", "IP adresi", "cüzdan adresi" eşleşmez). Yalnız değerin başladığı yer alınır.
_LABEL_RE = fre(
    r"(?:^[ \t]*|(?<=[;|\t])[ ]*)"
    r"(?:(?:ev|iş|teslimat|fatura|tebligat|yerleşim|ikamet|kargo|gönderim|açık|posta|müşteri|firma|şirket)[ ]+)?"
    r"(?:adres(?:i|im|imiz|iniz)?|ikametgah[ıi]?)"
    r"[ ]*(?:[:=]|\t)[ \t]*",
    re.M,
)
_U = "A-ZÇĞİÖŞÜ"
# blok/kapı kodu ("3C2", "12A", "B2"; büyük harfli: "10kg", "5g" değil; yalnız bir çapanın yanında uyumludur) ve
# rakama yapışık sözcük ("4ÇAYIROVA")
_CODE_RE = re.compile(rf"(?:[0-9]{{1,3}}[{_U}][0-9]{{0,3}}|[{_U}][0-9]{{1,3}})$")
_GLUED_RE = re.compile(rf"[0-9]{{1,4}}([{_L}]{{3,}})$")
_POSTAL_RE = re.compile(r"(?<![0-9.,])(0[1-9]|[1-7][0-9]|8[01])[0-9]{3}(?![0-9.,])")
_LABEL_WORDS = frozenset(
    fold_key(x)
    for x in "adres adresi adresim adresimiz adresiniz ev iş ikametgah ikamet teslimat fatura gönderim kargo şube ofis".split()
)
_CONNECTORS = frozenset({"no", "kat", "daire", "blok", "d", "k"})
# adresin kendi alan adları: ardından ":" gelse de adres sürer ("İlçe: Gebze İl: Kocaeli"); başka bir alan etiketi
# ("Telefon:", "Vergi No:" değil "Vergi:") adresi bitirir
_FIELD_WORDS = _CONNECTORS | frozenset(
    fold_key(x)
    for x in "apt apartman mah mh mahalle mahallesi sok sk sokak sokağı cad cd cadde caddesi blv bulvar bulvarı pk kodu kapı "
    "il ili ilçe ilçesi semt semti şehir şehri köy köyü belde beldesi mevki mevkii bina site sitesi ülke bölge belediye "
    "belediyesi numara numarası ofis dükkan dükkân giriş etap ada parsel pafta lojman zemin dış iç kısım".split()
)
# "Bina Adı: Yıldız", "Kapı Numarası: 5": adres alanının niteleyicisi (yalnız bir adres alanı sözcüğünün ardından)
_FIELD_SUFFIX = frozenset(fold_key(x) for x in "adı ismi no numarası kodu".split())
_CELL_SEPS = "\t;|"
# "Sipariş no 12 Ankara", "Model no: 5G İzmir": kayıt/belge numarasıdır; tek başına "no + il/ilçe" adres sayılmaz
_RECORD_NOUNS = frozenset(
    fold_key(x)
    for x in "sipariş fatura model seri ürün dosya sicil müşteri hesap poliçe takip referans ref kayıt parti belge evrak "
    "abone üye tesisat sözleşme ruhsat vergi kimlik başvuru talep işlem madde sayı karar esas protokol barkod stok "
    "kart şasi motor ilan teklif irsaliye fiş makbuz uçuş sefer bilet rezervasyon telefon tel gsm cep faks dahili "
    "versiyon sürüm revizyon form kod lot paket gönderi tescil dönem sayfa satır tablo şekil oda".split()
)
# adresin ardından gelen iletişim etiketi ("… Kocaeli Tel 0532 …") adresin parçası değildir
_CONTACT_WORDS = frozenset({"tel", "telefon", "gsm", "cep", "faks", "fax", "eposta", "mail", "tc", "tckn", "vkn"})
_PREV_WORD_RE = re.compile(rf"([{_L}]+)[ \t]*$")


def _true_sentence_start(text: str, pos: int) -> bool:
    """Metnin ya da cümlenin (., !, ?, satır sonu) ilk sözcüğü mü? (İki nokta sonrası sayılmaz: "Adresim: Ahmet Yılmaz Sok.")"""
    i = pos - 1
    while i >= 0 and text[i].isspace():
        if text[i] == "\n":
            return True
        i -= 1
    return i < 0 or text[i] in ".!?"


def _is_region(g: data.Geo, key: str) -> bool:
    return g.is_province_or_district(key) or key in g.semtler


class AddressRecognizer(Recognizer):
    name = "address"
    entities = ("ADRES",)

    def find(self, text: str, ctx: AnalysisContext) -> list[Span]:
        cf = ctx.casefolded
        g = data.geo()
        anchors = [(m.start(), m.end(), m.lastgroup or "") for m in _ANCHOR_RE.finditer(cf)]
        glued = {}
        for m in _GLUED_ANCHOR_RE.finditer(cf):
            tail = _GLUED_TAIL_RE.match(cf, m.end())
            # rakama yapışık sözcük yalnız il/ilçe/semt adıysa çapa sayılır ("D:4ÇAYIROVA"); "no 12adet" çapa değildir
            if tail and _is_region(g, fold_key(text[m.end() : tail.end()])):
                glued[m.start()] = (m.start(), m.end(), m.lastgroup or "")
        if glued:
            # aynı yerde başlayan kısa eşleşmenin ("d:4" ← "d:42gebze") yerini alır; sıra korunur
            anchors = sorted([x for x in anchors if x[0] not in glued] + list(glued.values()))
        labels = [m.end() for m in _LABEL_RE.finditer(cf)] if anchors else []  # etiketli alan da en az bir çapa ister
        postals = []
        for m in _POSTAL_RE.finditer(text):
            if m.group() in g.postal_codes:
                postals.append((m.start(), m.end()))
        if not anchors and not postals:
            return []
        toks = [(m.start(), m.end(), m.group()) for m in _TOKEN_RE.finditer(text)]
        if not toks:
            return []
        n_toks = len(toks)

        def tok_index(pos: int) -> int:
            lo, hi = 0, n_toks - 1
            while lo < hi:
                mid = (lo + hi) // 2
                if toks[mid][1] <= pos:
                    lo = mid + 1
                else:
                    hi = mid
            return lo

        # her token'ın bir çapa/posta kodu içinde olup olmadığı: tek geçişte (O(n))
        anchor_flags = [False] * n_toks
        for a, b in [(x, y) for x, y, _ in anchors] + postals:
            k = tok_index(a)
            while k < n_toks and toks[k][0] < b:
                if a <= toks[k][0] and toks[k][1] <= b:
                    anchor_flags[k] = True
                k += 1

        def in_anchor(i: int) -> bool:
            return anchor_flags[i]

        compat_cache: dict[int, bool] = {}

        def compatible(i: int) -> bool:
            v = compat_cache.get(i)
            if v is None:
                v = compat_cache[i] = _compatible(i)
            return v

        def _compatible(i: int) -> bool:
            s, e, w = toks[i]
            if in_anchor(i):
                return True
            if w in "/:-,.()":
                return True
            if w.isdigit():
                return len(w) <= 5
            # blok/kapı kodu yalnız bir çapaya komşuysa ("3C2 Blok", "Blok B4"); "… İstanbul 3Ç25 sonuçları" değil
            if _CODE_RE.match(w) and (i + 1 < n_toks and in_anchor(i + 1) or i > 0 and in_anchor(i - 1)):
                return True
            base = _APOS_SPLIT.split(w, 1)[0]
            glued_m = _GLUED_RE.match(base)
            if glued_m and g.is_place(fold_key(glued_m.group(1))):
                return True
            if is_capitalized(base) and fold_key(base) not in _LABEL_WORDS:
                return True
            k = fold_key(base)
            return k in _CONNECTORS or g.is_place(k)

        def cell_ok(k: int, step: int) -> bool:
            """Hücre ayracının (sekme, ";", "|") öbür yanı adresin devamı mı? Yakınında (6 token, aynı satır, kesintisiz
            uyumlu) bir çapa ya da yer adı olmalı: "Lale Sok.<TAB>12<TAB>Gebze" sürer; ad, tutar, telefon hücresine geçilmez."""
            t = k
            for _ in range(6):
                if not 0 <= t < n_toks or not compatible(t):
                    return False
                if t != k:
                    lo, hi = (t - 1, t) if step > 0 else (t, t + 1)
                    gap = text[toks[lo][1] : toks[hi][0]]
                    if len(gap) > 2 or "\n" in gap:
                        return False
                if in_anchor(t) or g.is_place(fold_key(_APOS_SPLIT.split(toks[t][2], 1)[0])):
                    return True
                t += step
            return False

        def phone_like(k: int) -> bool:
            """k'den başlayan çıplak rakam grupları telefon mu? ("0532 345 67 89", "+90 532 …", "(0532) 345 67 89")
            İlk grup 0 ya da + ile başlamalı, gruplar aynı satırda ve bitişik olmalı: kapı numarası sonraki satırdaki
            telefonla, tarihle ya da tutarla birleşip telefon sayılmaz ("Bağdat Cad. 100\\n0532 …"). Bu biçime
            uymayan telefonlar motorun kesişme kurtarmasına kalır."""
            w0 = toks[k][2]
            if not (w0[0] == "0" or toks[k][0] > 0 and text[toks[k][0] - 1] == "+"):
                return False
            n = total = 0
            prev_end = toks[k][0]
            for t in range(k, min(k + 8, n_toks)):
                st, en, w = toks[t]
                gap = text[prev_end:st]
                if len(gap) > 2 or any(c in "\n\t;|" for c in gap):
                    break
                if w.isdigit() and not in_anchor(t):
                    n, total = n + 1, total + len(w)
                elif w not in "()-.":
                    break
                prev_end = en
            return n >= 3 and total >= 10

        def addr_field(k: int) -> bool:
            """Ardından ":" gelen sözcük adresin kendi alanı mı ("İlçe:", "Kapı Numarası:", "Bina Adı:", "İstanbul:")?"""
            key = fold_key(toks[k][2])
            if key in _FIELD_WORDS or g.is_place(key):
                return True
            return key in _FIELD_SUFFIX and k > 0 and fold_key(toks[k - 1][2]) in _FIELD_WORDS

        seeds = {tok_index(a) for a, _, _ in anchors} | {tok_index(a) for a, _ in postals}
        # etiketli alanın ilk sözcüğü de tohumdur: çapa azsa da alan baştan itibaren taranır. Değerin ilk virgüllü
        # parçasında adres izi (çapa, yer adı, rakam) yoksa tohum alınmaz ("Adres: Ayşe Demir, Lale Sok. …": ad ayrı kalır);
        # o zaman alan virgülden sonra başlar. label_marks: etiketli alanın başladığı token'lar (bölge bunu içerirse etiketlidir)
        label_seeds: list[int] = []
        label_marks: list[int] = []
        for pos in labels:
            k = tok_index(pos)
            if not (k < n_toks and toks[k][0] >= pos and "\n" not in text[pos : toks[k][0]] and compatible(k)):
                continue
            keep = True
            for t in range(k, min(k + 12, n_toks)):
                w = toks[t][2]
                if t > k and "\n" in text[toks[t - 1][1] : toks[t][0]]:
                    break
                if in_anchor(t) or w[0].isdigit() or g.is_place(fold_key(_APOS_SPLIT.split(w, 1)[0])):
                    break
                if w == ",":
                    keep = False
                    if t + 1 < n_toks:
                        label_marks.append(t + 1)
                    break
            if keep:
                label_seeds.append(k)
                label_marks.append(k)
        label_marks.sort()
        seed_list = sorted(seeds | set(label_seeds))
        regions: list[tuple[int, int]] = []
        for n_seed, si in enumerate(seed_list):
            # Komşu tohuma varınca yürüyüş biter: o tohumun kendi yürüyüşü (sıfırdan sözcük sayacıyla) en az bu kadar
            # ilerler ve bölgeler aşağıda birleşir. Böylece uzun çapa dizilerinde toplam iş doğrusal kalır.
            stop_l = seed_list[n_seed - 1] if n_seed > 0 else -1
            stop_r = seed_list[n_seed + 1] if n_seed + 1 < len(seed_list) else n_toks
            # sola genişle: en fazla 5 sözcük; virgülde dur (önceki token çapa değilse)
            i, words = si, 0
            while i > stop_l and i - 1 >= 0 and compatible(i - 1):
                s_prev, e_prev, w_prev = toks[i - 1]
                gap = text[e_prev : toks[i][0]]
                if "\n" in gap and not in_anchor(i - 1) or len(gap) > 2:
                    break
                if any(c in _CELL_SEPS for c in gap) and not cell_ok(i - 1, -1):
                    break
                if w_prev == "," and not (i - 2 >= 0 and in_anchor(i - 2)):
                    break
                # önceki alanın etiketi ("Alıcı: Lale Sok. …") adresin parçası değildir; adresin kendi alanları sürer
                if (w_prev == ":" and not in_anchor(i - 1) and i - 2 >= 0 and toks[i - 2][2].isalpha()
                        and not in_anchor(i - 2) and not addr_field(i - 2)):
                    break
                # sıra sayısı noktası ("5. sokak") adresin parçasıdır; diğer noktalar cümle sınırı
                if w_prev == "." and not in_anchor(i - 1) and not (i - 2 >= 0 and toks[i - 2][2].isdigit()):
                    break
                if w_prev.isalpha():
                    words += 1
                    if words > 5:
                        break
                i -= 1
            j, words = si, 0
            while j < stop_r and j + 1 < n_toks and compatible(j + 1):
                gap = text[toks[j][1] : toks[j + 1][0]]
                if len(gap) > 2 or ("\n" in gap and not in_anchor(j + 1)):
                    break
                w_next = toks[j + 1][2]
                # ayrı sütundaki kapı numarası ("Lale Sok.<TAB>5"): çapanın hemen ardındaki kısa sayı hücresi
                if any(c in _CELL_SEPS for c in gap) and not cell_ok(j + 1, 1) and not (
                        in_anchor(j) and w_next.isdigit() and len(w_next) <= 4
                        and (j + 2 >= n_toks or toks[j + 2][0] > toks[j + 1][1])):
                    break
                if not in_anchor(j + 1):
                    # sonraki alan etiketi ("… Kocaeli Telefon: 0532 …"); adresin kendi alanları sürer ("İlçe: Gebze")
                    if w_next.isalpha() and j + 2 < n_toks and toks[j + 2][2] == ":" and not addr_field(j + 1):
                        break
                    # telefon adresin parçası değildir ("… Kocaeli 0532 345 67 89")
                    if w_next.isdigit() and phone_like(j + 1):
                        break
                # çapanın parçası olmayan nokta cümle sonudur ("...Karatay/Konya. Talep: ...")
                if w_next == "." and not in_anchor(j + 1) and not in_anchor(j):
                    break
                if w_next.isalpha() and not in_anchor(j + 1):
                    words += 1
                    if words > 8:
                        break
                j += 1
            regions.append((i, j))

        # bitişik/çakışan bölgeleri birleştir
        regions.sort()
        merged: list[list[int]] = []
        for a, b in regions:
            # (boşaltılmış bir aralığın, "\x00", iki yanı bitişik sayılmaz: motorun kesişme kurtarması)
            if merged and a <= merged[-1][1] + 1 and not (
                    a == merged[-1][1] + 1 and "\x00" in text[toks[a - 1][1] : toks[a][0]]):
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])

        anchor_starts = [x for x, _, _ in anchors]
        postal_starts = [x for x, _ in postals]
        tr_words = data.tr_words()
        out: list[Span] = []
        for a, b in merged:
            k = bisect.bisect_left(label_marks, a)
            labelled = k < len(label_marks) and label_marks[k] <= b
            # baştaki/sondaki noktalama ve etiket sözcüklerini kırp
            while a <= b and (toks[a][2] in "/:-,.()" or fold_key(toks[a][2]) in _LABEL_WORDS):
                a += 1
            # cümle başındaki sıradan sözcük ("Kartımı Alsancak Mah. …"): ardından büyük harfli ad geliyorsa adres değildir
            while (a + 1 <= b and toks[a][2].isalpha() and not in_anchor(a) and _true_sentence_start(text, toks[a][0])
                   and fold_key(toks[a][2]) in tr_words and not g.is_place(fold_key(toks[a][2]))
                   and toks[a + 1][2][:1].isupper() and toks[a + 1][2].isalpha() and not in_anchor(a + 1)):
                a += 1
            while b >= a and toks[b][2] in "/:-,(":
                b -= 1
            if b >= a and toks[b][2] == "." and not in_anchor(b):
                b -= 1
            while b > a and not in_anchor(b) and fold_key(toks[b][2]) in _CONTACT_WORDS:
                b -= 1
                while b > a and toks[b][2] in "/:-,(." and not in_anchor(b):
                    b -= 1
            if a > b:
                continue
            s, e = toks[a][0], toks[b][1]
            # çapa sınırını kesmesin
            k = bisect.bisect_left(anchor_starts, e) - 1
            if k >= 0 and anchors[k][0] < e < anchors[k][1]:
                e = anchors[k][1]
            lo, hi = bisect.bisect_left(anchor_starts, s), bisect.bisect_left(anchor_starts, e)
            seg = [x for x in anchors[lo:hi] if x[1] <= e]
            seg_anchors = [kind for _, _, kind in seg]
            lo, hi = bisect.bisect_left(postal_starts, s), bisect.bisect_left(postal_starts, e)
            seg_postal = [x for x in postals[lo:hi] if x[1] <= e]
            n_anchor = len(seg_anchors) + (1 if seg_postal else 0)
            seg_words = [fold_key(re.split(r"['’]", t[2])[0]) for t in toks[a : b + 1] if t[2][:1].isalpha()]
            seg_words += [fold_key(gm.group(1)) for t in toks[a : b + 1] if (gm := _GLUED_RE.match(_APOS_SPLIT.split(t[2], 1)[0]))]
            regions_in = {w for w in seg_words if g.is_province_or_district(w) or w in g.semtler}
            has_place = bool(regions_in)
            # "Sipariş no 12 Ankara": kayıt numarası; ilçe + il birlikteyse ("Aras Kargo No:5 Gebze Kocaeli") adrestir
            no_is_record = False
            if seg_anchors == ["no"] and len(regions_in) < 2:
                x0 = seg[0][0]
                prev = _PREV_WORD_RE.search(text, max(0, x0 - 24), x0)
                no_is_record = bool(prev and fold_key(prev.group(1)) in _RECORD_NOUNS)
            bare_number = any(t[2].isdigit() and len(t[2]) <= 4 for t in toks[a : b + 1])
            ok = n_anchor >= 2 and any(k != "site" for k in seg_anchors) or (
                n_anchor == 1 and has_place and (bool(seg_postal) or seg_anchors == ["no"] and not no_is_record)
            ) or (
                # etiketli adres alanı ("Adres: Çamlık Toki 3C2 Blok 7 Çayırova"): tek çapa yeter; il/ilçe yoksa çapa
                # "site/blok/plaza" türünden ya da kayıt numarası olmamalı ("Adres: Web Sitesi Kullanım Koşulları")
                labelled and n_anchor >= 1
                and (has_place or bool(seg_postal) or not no_is_record and any(k != "site" for k in seg_anchors))
            ) or (
                # "Bağdat Cad. 100 Kadıköy": tek cadde/sokak/bulvar çapası + kapı numarası + il/ilçe
                n_anchor == 1 and has_place and bare_number and seg_anchors in (["cad"], ["sok"], ["blv"])
            )
            if not ok:
                continue
            score = 0.8 + (0.1 if seg_postal else 0.0)
            v = text[s:e]
            # sondaki iyelik/hâl eki apostrofu ("İstanbul'da") span içinde kalabilir; normalize et
            norm = " ".join(fold_key(v).split())
            out.append(Span(s, e, "ADRES", v, score, self.name, norm))
        return out
