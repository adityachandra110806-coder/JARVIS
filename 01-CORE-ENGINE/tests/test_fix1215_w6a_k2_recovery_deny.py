"""fix1215 W6a K2 item 20 (JV-GOV-305): permanent-deny matching normalizes
systemd unit names (suffixes, instances) and covers the real audit,
authentication and database unit names."""

import pytest

from core.recovery_authorization import RecoveryAuthorizer, RecoveryVerdict

LISTED = ["auditd", "auditd.service", "systemd-journald", "systemd-journald.service",
          "journald", "sshd", "sshd.service", "ssh", "ssh.socket", "polkit", "sssd",
          "mariadb", "mysql", "mysqld", "redis", "postgresql.socket", "postgres.timer"]


@pytest.mark.parametrize("name", LISTED)
def test_gov305_listed_unit_names_are_forbidden_even_if_preauthorized(name):
    auth = RecoveryAuthorizer(pre_authorized={name}).authorize(name)
    assert auth.verdict is RecoveryVerdict.FORBIDDEN


@pytest.mark.parametrize("name", ["mysqld@replica.service", "sshd@22-10.0.0.1:22.service",
                                  "postgresql@16-main.service"])
def test_gov305_instance_forms_are_forbidden(name):
    assert RecoveryAuthorizer(pre_authorized={name}).authorize(name).verdict \
        is RecoveryVerdict.FORBIDDEN


def test_gov305_nginx_service_handling_unchanged():
    assert RecoveryAuthorizer(pre_authorized={"nginx"}).authorize("nginx.service").verdict \
        is RecoveryVerdict.AUTO_APPROVED
    assert RecoveryAuthorizer().authorize("nginx.service").verdict \
        is RecoveryVerdict.REQUIRES_APPROVAL
