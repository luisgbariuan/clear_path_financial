from clearpath.auth import check_password


def test_correct_password_passes():
    assert check_password("s3cret", "s3cret")


def test_wrong_password_fails():
    assert not check_password("guess", "s3cret")


def test_fails_closed_when_no_password_configured():
    assert not check_password("", None)
    assert not check_password("", "")
    assert not check_password("anything", None)


def test_non_ascii_password():
    assert check_password("contraseña", "contraseña")
    assert not check_password("contrasena", "contraseña")
