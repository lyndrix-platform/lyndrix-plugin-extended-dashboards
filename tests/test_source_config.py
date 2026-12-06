"""Validation of what an operator types into a source: URLs, folders, names, limits."""

import pytest

from app.model.sources import (
    SourceConfigError,
    check_document_path,
    check_source_name,
    normalize_config,
    repo_id,
    validate_branch,
    validate_git_url,
    validate_subdir,
)

GOOD_URLS = [
    "https://git.example.invalid/team/dashboards.git",
    "https://git.example.invalid:8443/team/dashboards",
    "ssh://git@git.example.invalid/team/dashboards.git",
    "ssh://git.example.invalid:2222/team/dashboards.git",
    "git@git.example.invalid:team/dashboards.git",
    "git@git.example.invalid:/srv/git/dashboards.git",
]

BAD_URLS = [
    "",
    None,
    "file:///etc",
    "file://localhost/etc",
    "/srv/repos/dashboards",
    "./relative/repo",
    "../repo",
    "ext::sh -c 'id'",
    "ext::sh%20-c%20id",
    "-oProxyCommand=id",
    "--upload-pack=id",
    "ssh://-oProxyCommand=id@host/x",
    "ssh://-host/x",
    "git@-host:team/x.git",
    "https://user:token@git.example.invalid/team/x.git",
    "https://token@git.example.invalid/team/x.git",
    "ssh://git:secret@git.example.invalid/team/x.git",
    "http://git.example.invalid/team/x.git",
    "git://git.example.invalid/team/x.git",
    "ftp://git.example.invalid/x",
    "https://git.example.invalid/team/x.git?token=abc",
    "https://git.example.invalid/team/x.git#frag",
    "https://git.example.invalid/../x",
    "https://git.example.invalid/team/ x.git",
    "https://git.example.invalid/team/x.git\n",
    "https://git.example.invalid\\team",
    "https:///team/x.git",
    "https://exa mple.invalid/x",
    "git@git.example.invalid:../x.git",
    "git@git.example.invalid://abs/x.git",
    "https://git.example.invalid:99999/x.git",
    "https://" + "a" * 600 + ".invalid/x.git",
]


@pytest.mark.parametrize("url", GOOD_URLS)
def test_plain_https_and_ssh_urls_are_accepted(url):
    assert validate_git_url(url) == url


@pytest.mark.parametrize("url", BAD_URLS)
def test_everything_else_is_refused(url):
    with pytest.raises(SourceConfigError):
        validate_git_url(url)


@pytest.mark.parametrize("subdir", ["", None, "dashboards", "dash/prod", "a.b/c_d-e"])
def test_good_subdirs(subdir):
    assert validate_subdir(subdir) == (subdir or "")


@pytest.mark.parametrize(
    "subdir", ["/abs", "..", "a/../b", "a/./b", "a//b", "a/", ".git", "a/.git/x", "a\\b", "a b", "-x/y", "x" * 300]
)
def test_bad_subdirs(subdir):
    with pytest.raises(SourceConfigError):
        validate_subdir(subdir)


@pytest.mark.parametrize("branch", ["main", "release/2026", "feature_x-1"])
def test_good_branches(branch):
    assert validate_branch(branch) == branch


@pytest.mark.parametrize("branch", ["", "-x", "a..b", "a b", "a~1", "a:b", "x.lock", "/x", "x/", "@{u}", "a\\b", None])
def test_bad_branches(branch):
    with pytest.raises(SourceConfigError):
        validate_branch(branch)


def test_source_names_are_slugs():
    assert check_source_name("team-a_1") == "team-a_1"
    for bad in ("", "Upper", "-x", "_x", "a b", "a/b", "x" * 49, None, "../x"):
        with pytest.raises(SourceConfigError):
            check_source_name(bad)


def test_document_paths_are_plain_yaml_file_names():
    assert check_document_path("tech.yaml") == "tech.yaml"
    assert check_document_path("access.yml") == "access.yml"
    for bad in ("a/b.yaml", "../a.yaml", ".hidden.yaml", "a.txt", "a.yaml.bak", "", "a b.yaml", "a\\b.yaml", None):
        with pytest.raises(SourceConfigError):
            check_document_path(bad)


def test_git_config_defaults_and_limits():
    config = normalize_config("git", {"url": "https://git.example.invalid/t/x.git"})
    assert config == {
        "url": "https://git.example.invalid/t/x.git",
        "branch": "main",
        "subdir": "",
        "interval_minutes": 15,
        "auth_type": "none",
    }
    for minutes in (4, 1441, 0, True, "15", 1.5):
        with pytest.raises(SourceConfigError):
            normalize_config("git", {"url": "https://git.example.invalid/t/x.git", "interval_minutes": minutes})
    assert (
        normalize_config("git", {"url": "https://git.example.invalid/t/x.git", "interval_minutes": 5})[
            "interval_minutes"
        ]
        == 5
    )
    assert normalize_config("git", {"url": "https://git.example.invalid/t/x.git", "interval_minutes": 1440})


def test_credentials_never_belong_in_the_config():
    for key in ("secret", "token", "password", "ssh_key", "has_secret"):
        with pytest.raises(SourceConfigError):
            normalize_config("git", {"url": "https://git.example.invalid/t/x.git", key: "x"})
    with pytest.raises(SourceConfigError):
        normalize_config("path", {"path": "/srv/x", "token": "x"})


def test_auth_type_must_fit_the_url():
    with pytest.raises(SourceConfigError):
        normalize_config("git", {"url": "https://git.example.invalid/t/x.git", "auth_type": "ssh"})
    with pytest.raises(SourceConfigError):
        normalize_config("git", {"url": "git@git.example.invalid:t/x.git", "auth_type": "token"})
    with pytest.raises(SourceConfigError):
        normalize_config("git", {"url": "https://git.example.invalid/t/x.git", "auth_type": "password"})
    assert normalize_config("git", {"url": "git@git.example.invalid:t/x.git", "auth_type": "ssh"})["auth_type"] == "ssh"


def test_path_and_db_configs():
    assert normalize_config("path", {"path": "/srv/dashboards"}) == {"path": "/srv/dashboards"}
    for bad in ({}, {"path": "relative"}, {"path": "/a/../b"}, {"path": ""}, {"path": "/a\x00b"}, {"path": 5}):
        with pytest.raises(SourceConfigError):
            normalize_config("path", bad)
    assert normalize_config("db", None) == {}
    with pytest.raises(SourceConfigError):
        normalize_config("db", {"x": 1})
    with pytest.raises(SourceConfigError):
        normalize_config("ftp", {})


def test_repo_id_follows_the_url_and_stays_a_safe_directory_name():
    first = repo_id("team-a", "https://git.example.invalid/t/x.git")
    assert first != repo_id("team-a", "https://git.example.invalid/t/y.git")
    assert first == repo_id("team-a", "https://git.example.invalid/t/x.git")
    assert all(c.isalnum() or c in "._-" for c in first)
