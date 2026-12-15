"""Static checks on the cluster configuration templates (bigdata/conf).

Every network endpoint must be loopback-only, security switches must stay on and no secret
may be committed. Live listener checks run in the cluster smoke tests (P1).
"""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

CONF = Path(__file__).resolve().parents[2] / "bigdata" / "conf"
LOOPBACK = {"127.0.0.1", "localhost"}
ENDPOINT_NAME = re.compile(r"(address|bind-host|bind\.host|hostname|\.host|bindAddress|uris|defaultFS|"
                           r"ConnectionURL|\.dir|logDirectory|archive)$", re.IGNORECASE)
HOST_IN_VALUE = re.compile(r"^(?:[a-z0-9+]+://)?([A-Za-z0-9.\-]+)(?::\d+)?(?:/|$)")


def xml_props(path: Path) -> dict[str, str]:
    root = ET.parse(path).getroot()
    return {p.findtext("name").strip(): (p.findtext("value") or "").strip() for p in root.iter("property")}


def spark_props(path: Path) -> dict[str, str]:
    props = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, _, value = line.partition(" ")
            props[key] = value.strip()
    return props


ALL = {p.relative_to(CONF).as_posix(): xml_props(p) for p in CONF.rglob("*.xml")}
ALL["spark/spark-defaults.conf"] = spark_props(CONF / "spark" / "spark-defaults.conf")


def endpoint_hosts():
    for file, props in ALL.items():
        for name, value in props.items():
            if (not ENDPOINT_NAME.search(name) or value in ("true", "false")
                    or value.startswith(("/", "file:")) or "${" in value):
                continue
            m = HOST_IN_VALUE.match(value.removeprefix("jdbc:"))
            if m:
                yield file, name, m.group(1)


def test_templates_exist():
    assert {"hadoop/core-site.xml", "hadoop/hdfs-site.xml", "hadoop/yarn-site.xml",
            "hive/hive-site.xml", "tez/tez-site.xml", "spark/spark-defaults.conf"} <= set(ALL)


@pytest.mark.parametrize("file,name,host", list(endpoint_hosts()))
def test_every_endpoint_is_loopback(file, name, host):
    assert host in LOOPBACK, f"{file}: {name} -> {host}"


def test_no_wildcard_bind_anywhere():
    for path in CONF.rglob("*"):
        if path.is_file():
            assert "0.0.0.0" not in path.read_text(encoding="utf-8"), path


def test_endpoint_check_covers_the_services():
    checked = {name for _, name, _ in endpoint_hosts()}
    for name in ("fs.defaultFS", "dfs.namenode.http-address", "dfs.datanode.address", "dfs.namenode.rpc-bind-host",
                 "yarn.resourcemanager.bind-host", "yarn.nodemanager.bind-host", "hive.metastore.uris",
                 "hive.server2.thrift.bind.host", "hive.server2.webui.host", "spark.driver.bindAddress",
                 "javax.jdo.option.ConnectionURL"):
        assert name in checked, name


@pytest.mark.parametrize("file,name,value", [
    ("hadoop/core-site.xml", "hadoop.http.authentication.simple.anonymous.allowed", "false"),
    ("hadoop/core-site.xml", "hadoop.http.cross-origin.enabled", "false"),
    ("hadoop/hdfs-site.xml", "dfs.permissions.enabled", "true"),
    ("hadoop/hdfs-site.xml", "dfs.webhdfs.rest-csrf.enabled", "true"),
    ("hadoop/yarn-site.xml", "yarn.acl.enable", "true"),
    ("hadoop/yarn-site.xml", "yarn.resourcemanager.webapp.rest-csrf.enabled", "true"),
    ("hadoop/yarn-site.xml", "yarn.resourcemanager.webapp.ui-actions.enabled", "false"),
    ("hive/hive-site.xml", "hive.server2.enable.doAs", "false"),
    ("hive/hive-site.xml", "hive.metastore.schema.verification", "true"),
    ("spark/spark-defaults.conf", "spark.acls.enable", "true"),
])
def test_security_switches(file, name, value):
    assert ALL[file][name] == value


def test_no_secrets_committed():
    for file, props in ALL.items():
        for name, value in props.items():
            assert "password" not in name.lower(), f"{file}: {name} must come from the credential store"
    secret = re.compile(r"(password|secret|token)\s*[=:]\s*\S+", re.IGNORECASE)
    for path in CONF.rglob("*"):
        if path.is_file():
            assert not secret.search(path.read_text(encoding="utf-8")), path


def test_versions_match_the_compatibility_decision():
    spark = ALL["spark/spark-defaults.conf"]
    assert spark["spark.sql.hive.metastore.version"] == "4.1.0"      # Spark 4.1.x documents up to 4.1.0
    assert "java-17" in spark["spark.executorEnv.JAVA_HOME"]
    assert "java-17" in ALL["tez/tez-site.xml"]["tez.task.launch.env"]


def test_eol_hive_mitigation_stays_on():
    """Hive 4.1.0 (EOL) is kept for Spark compatibility only with direct SQL off: the
    vulnerability fixed in 4.2.1 is in the metastore's direct-SQL partition path."""
    hive = ALL["hive/hive-site.xml"]
    assert hive["hive.metastore.try.direct.sql"] == "false"
    assert hive["hive.metastore.try.direct.sql.ddl"] == "false"
    assert hive["hive.server2.authentication"] == "NONE"   # i.e. no SAML code path in use


def test_inbound_guard_drops_everything_but_loopback():
    """The nft guard backs up the one listener Hadoop cannot bind to loopback (ShuffleHandler)."""
    rules = [line.split("#")[0].strip() for line in
             (CONF / "nftables" / "bigdata.nft").read_text(encoding="utf-8").splitlines()]
    rules = [r for r in rules if r]
    assert "type filter hook input priority filter; policy drop;" in rules
    accepts = [r for r in rules if r.endswith("accept")]
    assert accepts == [
        'iif "lo" accept',
        'iifname "loopback0" ip saddr 127.0.0.0/8 ip daddr 127.0.0.0/8 accept',
        'iifname "loopback0" ip6 saddr ::1 ip6 daddr ::1 accept',
        "ct state established,related accept",
        "meta l4proto { icmp, ipv6-icmp } accept",
    ], "a new accept rule must be reviewed: the distro serves nothing to the network"
    assert not any("dport" in r for r in rules), "no port may be opened inbound"
