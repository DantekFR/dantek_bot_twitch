"""Rafale de Cheer (18/12) : une alerte cumulée par viewer au lieu d'une par Cheer (overlay/rafale.py)."""
from dantek_bot_twitch.overlay.rafale import RafaleBits


def _rafale():
    t = [0.0]
    alertes = []
    r = RafaleBits(lambda nom, bits, nb: alertes.append((nom, bits, nb)), calme=20, max_attente=60,
                   horloge=lambda: t[0])
    return r, t, alertes


def test_un_seul_cheer_alerte_tout_de_suite():
    r, t, alertes = _rafale()
    r.cheer("1", "Moustik", 100)
    assert alertes == [("Moustik", 100, 1)]
    t[0] = 30
    r.tic()
    assert alertes == [("Moustik", 100, 1)] and not r.groupes


def test_rafale_cumulee_quand_le_viewer_s_arrete():
    r, t, alertes = _rafale()
    for i in range(10):          # 10 Cheer de 10, toutes les 2 s
        t[0] = 2 * i
        r.cheer("1", "viewer_test", 10)
        r.tic()
    assert alertes == [("viewer_test", 10, 1)]     # pendant la rafale : rien de plus
    t[0] = 18 + 20
    r.tic()
    assert alertes == [("viewer_test", 10, 1), ("viewer_test", 90, 9)]


def test_longue_rafale_une_alerte_par_minute_au_plus():
    r, t, alertes = _rafale()
    for i in range(361):         # 12 min, un Cheer toutes les 2 s (le 18/12)
        t[0] = 2 * i
        r.cheer("1", "viewer_test", 10)
        r.tic()
    t[0] += 21
    r.tic()
    assert sum(b for _, b, _ in alertes) == 3610 and sum(n for *_, n in alertes) == 361
    assert len(alertes) <= 14    # au lieu de 361


def test_deux_viewers_ne_se_melangent_pas():
    r, t, alertes = _rafale()
    r.cheer("1", "A", 10)
    r.cheer("2", "B", 50)
    t[0] = 1
    r.cheer("1", "A", 10)
    t[0] = 25
    r.tic()
    assert alertes == [("A", 10, 1), ("B", 50, 1), ("A", 10, 1)]


def test_nouveau_cheer_apres_le_calme_repart_a_zero():
    r, t, alertes = _rafale()
    r.cheer("1", "A", 10)
    t[0] = 25
    r.tic()
    r.cheer("1", "A", 500)
    assert alertes == [("A", 10, 1), ("A", 500, 1)]
