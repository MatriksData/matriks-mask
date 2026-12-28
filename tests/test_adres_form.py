"""Form/tablo biçimindeki adres alanları: adres, yanındaki telefon/e-posta ile kesişip düşmemeli. Değerler sentetiktir."""

from __future__ import annotations

import pytest
from conftest import engine_for

from matriks_pii.session import MaskSession

FORM = (
    "Sayın Yetkili,\n\nAşağıda detayı verilen talep formunu aktif edebilir misiniz;\n\n"
    "TALEP FORMU\n"
    "Müşteri No\t1234\n"
    "Ünvanı\tAYŞE DEMİR\n"
    "Adres\tÇAMLIK MAH. ÇAMLIK TOKİ NO:3C2-7 D:4ÇAYIROVA KOCAELİ\n"
    "E-Posta\tayse@ornek.com\n"
    "Telefon\t+905323456789\n"
    "Şube\tGenel Müdürlük 1\n"
)


def _mask(text: str) -> tuple[str, dict[str, str]]:
    eng = engine_for({})
    s = MaskSession(eng.cfg)
    return eng.mask_text(text, s)[0], dict(s.map)


def test_form_table_address_is_masked() -> None:
    masked, m = _mask(FORM)
    assert "Adres\t<ADRES_1>\n" in masked
    assert m["<ADRES_1>"] == "ÇAMLIK MAH. ÇAMLIK TOKİ NO:3C2-7 D:4ÇAYIROVA KOCAELİ"
    assert "Ünvanı\t<KISI_1>\n" in masked and "E-Posta\t<EPOSTA_1>\n" in masked and "Telefon\t<TELEFON_1>\n" in masked
    assert "Müşteri No\t1234\n" in masked and "Şube\tGenel Müdürlük 1\n" in masked  # adres dışına taşmaz


@pytest.mark.parametrize(
    ("text", "expect"),
    [
        # adresin ardından aynı satırda telefon: adres span'i telefona uzanıp tümden düşmemeli
        ("Adres: Lale Sok. No:5 Gebze Kocaeli Telefon: 0532 345 67 89", "Adres: <ADRES_1> Telefon: <TELEFON_1>"),
        ("Adres: Lale Sok. No:5 Gebze Kocaeli Tel 0532 345 67 89", "Adres: <ADRES_1> Tel <TELEFON_1>"),
        ("Lale Sok. No:5 Gebze Kocaeli Telefon: 0532 345 67 89", "<ADRES_1> Telefon: <TELEFON_1>"),
        # tablo satırı: hücre sınırı (sekme) aşılmaz
        ("Ad\tAyşe Demir\tAdres\tGül Sok. No:3 Karşıyaka İzmir\tTel\t0532 345 67 89",
         "Ad\t<KISI_1>\tAdres\t<ADRES_1>\tTel\t<TELEFON_1>"),
        ("Adres    Zafer Cad. 12/A Çankaya Ankara     E-posta   a@ornek.com", "Adres    <ADRES_1>     E-posta   <EPOSTA_1>"),
        ("Lale Sok. No:5 Gebze Kocaeli Tel: (0532) 345 67 89", "<ADRES_1> Tel: <TELEFON_1>"),
        ("Lale Sok. No:5 Gebze Kocaeli +90 532 345 67 89", "<ADRES_1> <TELEFON_1>"),
        ("AYŞE DEMİR\tÇamlık Mah. Lale Sok. No:5 Gebze Kocaeli\t0532 345 67 89", "<KISI_1>\t<ADRES_1>\t<TELEFON_1>"),
        # etiketli alan satırın kalanını yutmaz; başka varlıkla kesişip düşmez
        ("Adres: Atatürk Mah. Çınar Sok. No:5 Çankaya Ankara, vergi no 1234567890", "Adres: <ADRES_1>, vergi no <VKN_1>"),
        ("Adres: Atatürk Mah. Gül Sok. No:5 Çankaya Ankara. Kargom ne zaman gelir, bilgi verir misiniz?",
         "Adres: <ADRES_1>. Kargom ne zaman gelir, bilgi verir misiniz?"),
        ("Ev adresi: Lale Sok. No:5 Çankaya Ankara; İş adresi: Gül Cad. No:7 Kadıköy İstanbul",
         "Ev adresi: <ADRES_1>; İş adresi: <ADRES_2>"),
        ("| Adres: Lale Sok. No:5 Çankaya Ankara | Sipariş gecikti, lütfen bakın |",
         "| Adres: <ADRES_1> | Sipariş gecikti, lütfen bakın |"),
        ("Adres: Zafer Mah. 12. Cad. No:3 06100 Çankaya/Ankara Not: zili çalmayın", "Adres: <ADRES_1> Not: zili çalmayın"),
        # adres olmayan "adres" alanları
        ("E-posta adresi: ayse@ornek.com", "E-posta adresi: <EPOSTA_1>"),
        ("Adres: https://ornek.com/ankara/2024", "Adres: https://ornek.com/ankara/2024"),
        ("MAC adresi: 00:1B:44:11:3A:B7", "MAC adresi: 00:1B:44:11:3A:B7"),
    ],
)
def test_address_field_boundaries(text: str, expect: str) -> None:
    assert _mask(text)[0] == expect


def test_json_address_field_uses_label_prefix() -> None:
    eng = engine_for({})
    spans = eng.analyze_with_prefix("Çamlık Toki 3C2 Blok 7 Çayırova Kocaeli", "adres: ")
    assert [(s.entity, s.text) for s in spans] == [("ADRES", "Çamlık Toki 3C2 Blok 7 Çayırova Kocaeli")]


def test_label_scan_is_linear_on_tab_runs() -> None:
    """Etiket deseni sekme dizilerinde geri izlemeye düşmemeli (ikinci dereceden yol saniyeler sürerdi)."""
    import time

    eng = engine_for({})
    t0 = time.perf_counter()
    for text in ("\t" * 20000, "Adres" + "\t" * 20000, " \t" * 10000, ("Adres\t" + "\t" * 2000 + "\n") * 20):
        eng.analyze(text)
    assert time.perf_counter() - t0 < 3.0


@pytest.mark.parametrize(
    ("text", "expect"),
    [
        # ad hücresi adres hücresinin yanında: ad adayı adresin ilk sözcüğüne taşsa da ikisi de maskelenir
        ("AYŞE DEMİR\tFATİH MAH. LALE SOK. NO:5 GEBZE KOCAELİ\t0532 345 67 89", "<KISI_1>\t<ADRES_1>\t<TELEFON_1>"),
        ("Hasan Çelik\tLale Sok. No:5 Gebze Kocaeli", "<KISI_1>\t<ADRES_1>"),
        ("1\tAyşe Demir\tFatih Mah. Lale Sok. No:5 Gebze Kocaeli\t10000000146", "1\t<KISI_1>\t<ADRES_1>\t<TCKN_1>"),
        ("Ayşe Demir;Lale Sok. No:5 Gebze Kocaeli;0532 345 67 89", "<KISI_1>;<ADRES_1>;<TELEFON_1>"),
        ("Zeynep Şahin Çamlık Mah. Lale Sok. No:5 Gebze Kocaeli 0532 345 67 89", "<KISI_1> <ADRES_1> <TELEFON_1>"),
        # sütunlara bölünmüş adres tek adrestir; tutar ve telefon sütununa taşmaz
        ("Lale Sok.\t12\tGebze\tKocaeli", "<ADRES_1>"),
        ("Atatürk Bulvarı\t45\t3\tÇankaya\tAnkara", "<ADRES_1>"),
        ("Çamlık Mah.\tLale Sok.\t5\tGebze\tKocaeli", "<ADRES_1>"),
        ("Lale Sok. No:5\tZemin Kat\tGebze Kocaeli", "<ADRES_1>"),
        ("Ayşe Demir\tLale Sok. No:5 Gebze Kocaeli\t1.250,00 TL", "<KISI_1>\t<ADRES_1>\t1.250,00 TL"),
        # rakama yapışık büyük harfli sözcük ve bitişik yazılmış çapalar adresi kesmez
        ("ÇAMLIK MAH. 100YIL CAD. NO:5 GEBZE KOCAELİ", "<ADRES_1>"),
        ("ÇAMLIK MAH. TOKİ 2ETAP B4 BLOK D:12 GEBZE KOCAELİ", "<ADRES_1>"),
        ("LALE SOK. DAİRE:12KAT:3 GEBZE", "<ADRES_1>"),
        ("YILDIZ APT. KAT:10DAİRE:25 GEBZE KOCAELİ", "<ADRES_1>"),
        ("Lale Sok. No:5 D:3Gebze'de oturuyorum", "<ADRES_1> oturuyorum"),
        # adresin kendi alan etiketleri adresi bitirmez
        ("Lale Sokak Kapı Numarası: 5 Gebze Kocaeli", "<ADRES_1>"),
        ("Çamlık Mah. Lale Sok. No:5 İlçesi: Gebze İli: Kocaeli", "<ADRES_1>"),
        ("Lale Sok. No:5 Kat:2 Bina Adı: Yıldız İlçe: Gebze İl: Kocaeli", "<ADRES_1>"),
        ("Atatürk Mah. Gül Sok. No:5 Kadıköy/İstanbul: buraya gönderin", "<ADRES_1>: buraya gönderin"),
        # kayıt adı gibi görünen adres sözcükleri ("Sıra", "Bölüm") ve ilçe + il
        ("Yeni Sanayi 3. Sıra No:12 Selçuklu Konya", "<ADRES_1>"),
        ("Çamlık Toki 2. Bölüm No:15 Çayırova Kocaeli", "<ADRES_1>"),
        ("Aras Kargo No:5 Gebze Kocaeli", "Aras Kargo <ADRES_1>"),
        ("Sipariş no 12 Ankara", "Sipariş no 12 Ankara"),
        # etiketli alanda alıcı adı ayrı kalır; araya giren başka varlık adresi düşürmez
        ("Teslimat adresi: Ayşe Demir, Çamlık Toki 3C2 Blok 7 Çayırova", "Teslimat adresi: <KISI_1>, <ADRES_1>"),
        ("Adres: Ayşe Demir, 34 ABC 123, Lale Sok. No:5 Gebze Kocaeli", "Adres: <KISI_1>, <PLAKA_1>, <ADRES_1>"),
        ("Adres: Web Sitesi Kullanım Koşulları", "Adres: Web Sitesi Kullanım Koşulları"),
        ("Adres: Yukarıdaki ile aynı, sadece Kat 2 yerine Kat 3 olacak", "Adres: Yukarıdaki ile aynı, sadece Kat 2 yerine Kat 3 olacak"),
        ("Şirket merkezi Levent Plaza Kat 5 Şişli İstanbul 3Ç25 sonuçlarını açıkladı.",
         "Şirket merkezi <ADRES_1> 3Ç25 sonuçlarını açıkladı."),
    ],
)
def test_address_review_regressions(text: str, expect: str) -> None:
    assert _mask(text)[0] == expect


@pytest.mark.parametrize(
    ("text", "expect"),
    [
        # öncelikli bir varlık adres adayıyla kesişince adres tümden düşmez (kalan parça adres kuralından yeniden geçer)
        ("Adres: Lale Sok. No:5 Gebze Kocaeli 0532 3456789", "Adres: <ADRES_1> <TELEFON_1>"),
        ("0532 345 67 89 Lale Sok. No:5 Gebze Kocaeli", "<TELEFON_1> <ADRES_1>"),
        ("Lale Sok. No:5 Gebze Kocaeli TR330006100519786457841326", "<ADRES_1> <IBAN_1>"),
        ("Lale Sok. No:5 Gebze Kocaeli 34 AB 123 plakalı araç", "<ADRES_1> <PLAKA_1> plakalı araç"),
        ("Lale Sok. No:5 Gebze Kocaeli 12.03.1985 doğumlu", "<ADRES_1> <DOGUM_TARIHI_1> doğumlu"),
        # çapaları kesişen varlıkta kalan sahte aday geri gelmez
        ("Nüfusa kayıtlı olduğu cilt no: 12, aile sıra no: 345, sıra no: 6",
         "Nüfusa kayıtlı olduğu cilt no: <NUFUS_KAYIT_1>, aile sıra no: <NUFUS_KAYIT_2>, sıra no: <NUFUS_KAYIT_3>"),
    ],
)
def test_address_survives_overlap_with_stronger_entity(text: str, expect: str) -> None:
    masked, m = _mask(text)
    assert masked == expect
    assert all(k[1:-1].rsplit("_", 1)[0] != "ADRES" or v.startswith("Lale Sok.") for k, v in m.items())


@pytest.mark.parametrize(
    ("text", "expect"),
    [
        # kapı numarası, sonraki satırdaki telefon/tarih/tutar ile birleşip "telefon" sayılmaz
        ("Kadıköy Bağdat Cad. 100\n0532 345 67 89", "<ADRES_1>\n<TELEFON_1>"),
        ("Ayşe Demir\nKadıköy Bağdat Cad. 100\n0532 345 67 89\nayse@ornek.com", "<KISI_1>\n<ADRES_1>\n<TELEFON_1>\n<EPOSTA_1>"),
        ("Kadıköy Bağdat Cad. 100\n12.05.2025", "<ADRES_1>\n12.05.2025"),
        ("Karşıyaka Girne Bulvarı 245\n1.250.000,00 TL", "<ADRES_1>\n1.250.000,00 TL"),
        ("Gebze Çamlık Mah. 1071 Sok. 105\n0532 345 67 89", "<ADRES_1>\n<TELEFON_1>"),
        ("Teslimat adresi: Odunpazarı Bağdat Sok. 869 | +90 232 815 98 54", "Teslimat adresi: <ADRES_1> | <TELEFON_1>"),
        ("Bağdat Cad. 100 0532 345 67 89 Kadıköy", "<ADRES_1> <TELEFON_1> Kadıköy"),
        # kesişen varlığın iki yanında da adres: ikisi de kalır; önceki alanın etiketi adrese girmez
        ("Gönderici: Lale Sok. No:5 Gebze Kocaeli 0532 345 67 89 Alıcı: Gül Cad. No:7 Kadıköy İstanbul 0533 345 67 89",
         "Gönderici: <ADRES_1> <TELEFON_1> Alıcı: <ADRES_2> <TELEFON_2>"),
        ("Lale Sok. No:5 Gebze Kocaeli 34 ABC 123 Gül Cad. No:7 Kadıköy İstanbul", "<ADRES_1> <PLAKA_1> <ADRES_2>"),
        ("Lale Sok. No:5 Gebze Kocaeli 34 ABC 123\nLale Sok. No:7 Gebze Kocaeli 06 AB 1234",
         "<ADRES_1> <PLAKA_1>\n<ADRES_2> <PLAKA_2>"),
        # ikinci fazda (konum) kesişen adres parçası, ilk fazda ayrıldığı varlığa yeniden uzanıp düşmez
        ("Plaka 34 ABC 123 Çamlık Mah. Gül Cad. No:7 Gebze Kocaeli 40.8021, 29.4307 konumundayım",
         "Plaka <PLAKA_1> <ADRES_1> <KONUM_1> konumundayım"),
        # adresle kesişen ad adayından kalan tek sözcük ad sözlüğünde değilse kişi sayılmaz
        ("Sayın Yetkili İkametgah Çamlık Mh., Şehit Ali Kaya Caddesi, No:234, Çankaya - Ankara",
         "Sayın Yetkili İkametgah <ADRES_1>"),
    ],
)
def test_address_second_review_regressions(text: str, expect: str) -> None:
    assert _mask(text)[0] == expect


def test_ignored_address_does_not_shadow_person() -> None:
    """ADRES maskelenmiyorsa (IGNORE/LOG) kurtarılan adres parçası kişi adını elememeli."""
    for action in ("IGNORE", "LOG"):
        eng = engine_for({"entities": {"ADRES": action}})
        masked = eng.mask_text("0532 345 67 89 Ayşe Demir Lale Sok. No:5 Gebze Kocaeli", MaskSession(eng.cfg))[0]
        assert masked.startswith("<TELEFON_1> <KISI_1>"), masked


def test_split_spans_restore_exactly() -> None:
    from matriks_pii.revert import Reverter

    eng = engine_for({"suffix_repair": False})
    for text in (
        "Ayşe Demir\tFatih Mah. Lale Sok. No:5 Gebze Kocaeli\t0532 345 67 89",
        "Lale Sok. No:5 Gebze Kocaeli 34 ABC 123 Gül Cad. No:7 Kadıköy İstanbul",
        "Zeynep Şahin Çamlık Mah. Lale Sok. No:5 Gebze Kocaeli 0532 345 67 89",
    ):
        s = MaskSession(eng.cfg)
        masked = eng.mask_text(text, s)[0]
        assert Reverter(s.map, s.entities, eng.cfg, reserved=s.reserved).revert(masked) == text


def test_address_walk_is_linear_on_anchor_runs() -> None:
    """Art arda binlerce çapa: her tohum komşu tohumda durur, toplam iş doğrusal kalır (eskiden 40 KB ≈ 15 sn)."""
    import time

    eng = engine_for({})
    t0 = time.perf_counter()
    for text in ("no 1 " * 8000, "d:4GEBZE " * 5000, "kat 1 2 3 4 5 6 7 8 " * 4000, "Kat 1 3C2 Blok " * 3000,
                 "Adres: A Kat 1\n" * 6000, "Lale Sok. No:5 Gebze Kocaeli 0532 345 67 89 " * 2000,
                 "Lale Sok. No:5 Gebze 34 ABC 123 Ankara İzmir 06 AB 1234 " * 1600, "Çamlık Mah. Lale Sok. No:5 Gebze Kocaeli\n" * 2200):
        eng.analyze(text)
    assert time.perf_counter() - t0 < 8.0
