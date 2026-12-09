#!/usr/bin/env python3
import json
import os
import pathlib
import ssl
import time
import urllib.error
import urllib.request

API_BASE = "https://kubernetes.default.svc"
TOKEN_PATH = "/var/run/secrets/kubernetes.io/serviceaccount/token"
CA_PATH = "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
LOKI_URL = os.environ.get(
    "LOKI_URL",
    "http://loki.observability.svc.cluster.local:3100/loki/api/v1/push",
)
CONNTRACK_FILE = os.environ.get("CONNTRACK_FILE", "/proc/net/nf_conntrack")
INTERVAL = float(os.environ.get("INTERVAL_SECONDS", "10"))
NAMESPACES = {
    item.strip()
    for item in os.environ.get(
        "NETFLOW_NAMESPACES", "test-social-network,default,loadgen,observability"
    ).split(",")
    if item.strip()
}
EXCLUDED_PORTS = {
    int(item)
    for item in os.environ.get("NETFLOW_EXCLUDED_PORTS", "53").split(",")
    if item.strip()
}
SERVICE_NAME = os.environ.get("NETFLOW_SERVICE_NAME", "netflow-collector")
AGENT_IP = os.environ.get("AGENT_IP", "")
ONCE = os.environ.get("NETFLOW_ONCE", "") == "1"


def log(message):
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), message, flush=True)


class KubeClient:
    def __init__(self):
        self.token = pathlib.Path(TOKEN_PATH).read_text().strip()
        self.context = ssl.create_default_context(cafile=CA_PATH)

    def get(self, path):
        request = urllib.request.Request(
            API_BASE + path,
            headers={
                "Authorization": "Bearer " + self.token,
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(
            request, context=self.context, timeout=15
        ) as response:
            return json.load(response)


def controller_ref(resource):
    for reference in resource.get("metadata", {}).get("ownerReferences") or []:
        if reference.get("controller"):
            return reference
    return None


def load_metadata(client):
    nodes = client.get("/api/v1/nodes").get("items", [])
    node_ips = {}
    for node in nodes:
        for address in node.get("status", {}).get("addresses", []):
            if address.get("type") == "InternalIP":
                node_ips[node["metadata"]["name"]] = address.get("address", "")
                break

    replicasets = client.get("/apis/apps/v1/replicasets").get("items", [])
    replicaset_owners = {}
    for replicaset in replicasets:
        metadata = replicaset.get("metadata", {})
        owner = controller_ref(replicaset)
        if owner:
            replicaset_owners[
                (metadata.get("namespace", ""), metadata.get("name", ""))
            ] = (owner.get("kind", ""), owner.get("name", ""))

    endpoints = {}
    pods = client.get("/api/v1/pods").get("items", [])
    for pod in pods:
        metadata = pod.get("metadata", {})
        status = pod.get("status", {})
        spec = pod.get("spec", {})
        namespace = metadata.get("namespace", "")
        name = metadata.get("name", "")
        owner = controller_ref(pod)
        owner_type = "Pod"
        owner_name = name
        if owner:
            owner_type = owner.get("kind", "Pod")
            owner_name = owner.get("name", name)
            if owner_type == "ReplicaSet":
                mapped = replicaset_owners.get((namespace, owner_name))
                if mapped:
                    owner_type, owner_name = mapped
        node_name = spec.get("nodeName", "")
        endpoint = {
            "type": "Pod",
            "name": name,
            "namespace": namespace,
            "owner_type": owner_type,
            "owner_name": owner_name,
            "host_ip": node_ips.get(node_name, ""),
            "host_name": node_name,
        }
        addresses = set()
        if status.get("podIP"):
            addresses.add(status["podIP"])
        for address in status.get("podIPs") or []:
            if address.get("ip"):
                addresses.add(address["ip"])
        for address in addresses:
            endpoints[address] = endpoint

    services = client.get("/api/v1/services").get("items", [])
    for service in services:
        metadata = service.get("metadata", {})
        spec = service.get("spec", {})
        address = spec.get("clusterIP", "")
        if not address or address in ("None", "0.0.0.0"):
            continue
        name = metadata.get("name", "")
        endpoints[address] = {
            "type": "Service",
            "name": name,
            "namespace": metadata.get("namespace", ""),
            "owner_type": "Service",
            "owner_name": name,
            "host_ip": "",
            "host_name": "",
        }
    return endpoints, node_ips


def values_for(tokens, key):
    return [value for token_key, value in tokens if token_key == key]


def parse_conntrack_line(line):
    parts = line.split()
    if len(parts) < 5 or parts[0] not in ("ipv4", "ipv6"):
        return None
    protocol = parts[2].lower()
    if protocol not in ("tcp", "udp"):
        return None
    tokens = []
    for part in parts:
        if "=" in part:
            key, value = part.split("=", 1)
            tokens.append((key, value))
    sources = values_for(tokens, "src")
    destinations = values_for(tokens, "dst")
    sport_values = values_for(tokens, "sport")
    dport_values = values_for(tokens, "dport")
    packet_values = values_for(tokens, "packets")
    byte_values = values_for(tokens, "bytes")
    if not sources or not destinations:
        return None
    if not sport_values or not dport_values:
        return None
    return {
        "protocol": protocol,
        "orig": {
            "src": sources[0],
            "dst": destinations[0],
            "sport": int(sport_values[0]),
            "dport": int(dport_values[0]),
            "packets": int(packet_values[0]) if packet_values else 0,
            "bytes": int(byte_values[0]) if byte_values else 0,
        },
        "reply": {
            "src": sources[1] if len(sources) > 1 else "",
            "dst": destinations[1] if len(destinations) > 1 else "",
            "sport": int(sport_values[1]) if len(sport_values) > 1 else 0,
            "dport": int(dport_values[1]) if len(dport_values) > 1 else 0,
            "packets": int(packet_values[1]) if len(packet_values) > 1 else 0,
            "bytes": int(byte_values[1]) if len(byte_values) > 1 else 0,
        },
    }


def endpoint_for(endpoints, address):
    return endpoints.get(address)


def build_record(source, destination, source_port, destination_port, protocol, packets, bytes_count, reverse):
    now_ms = int(time.time() * 1000)
    return {
        "SrcAddr": source.get("address", ""),
        "DstAddr": destination.get("address", ""),
        "SrcPort": source_port,
        "DstPort": destination_port,
        "Proto": protocol.upper(),
        "Bytes": bytes_count,
        "Packets": packets,
        "SrcK8S_Type": source["endpoint"]["type"],
        "SrcK8S_Namespace": source["endpoint"]["namespace"],
        "SrcK8S_Name": source["endpoint"]["name"],
        "SrcK8S_OwnerType": source["endpoint"]["owner_type"],
        "SrcK8S_OwnerName": source["endpoint"]["owner_name"],
        "SrcK8S_HostIP": source["endpoint"].get("host_ip", ""),
        "SrcK8S_HostName": source["endpoint"].get("host_name", ""),
        "DstK8S_Type": destination["endpoint"]["type"],
        "DstK8S_Namespace": destination["endpoint"]["namespace"],
        "DstK8S_Name": destination["endpoint"]["name"],
        "DstK8S_OwnerType": destination["endpoint"]["owner_type"],
        "DstK8S_OwnerName": destination["endpoint"]["owner_name"],
        "DstK8S_HostIP": destination["endpoint"].get("host_ip", ""),
        "DstK8S_HostName": destination["endpoint"].get("host_name", ""),
        "K8S_FlowLayer": "pod"
        if source["endpoint"]["type"] == "Pod"
        and destination["endpoint"]["type"] == "Pod"
        else "service",
        "FlowDirection": 1 if reverse else 0,
        "AgentIP": AGENT_IP,
        "service_name": SERVICE_NAME,
        "TimeFlowStart": now_ms,
        "TimeFlowEnd": now_ms,
        "DnsErrno": 0,
    }


def labels_for(record):
    return {
        "job": "netflow",
        "service_name": SERVICE_NAME,
        "SrcK8S_Type": record["SrcK8S_Type"],
        "SrcK8S_Namespace": record["SrcK8S_Namespace"],
        "SrcK8S_OwnerName": record["SrcK8S_OwnerName"],
        "DstK8S_Type": record["DstK8S_Type"],
        "DstK8S_Namespace": record["DstK8S_Namespace"],
        "DstK8S_OwnerName": record["DstK8S_OwnerName"],
        "K8S_FlowLayer": record["K8S_FlowLayer"],
    }


def add_flow(flows, seen, source_address, dest_address, source_port, dest_port, protocol, packets, bytes_count, reverse, endpoints):
    if source_address == dest_address:
        return
    if dest_port in EXCLUDED_PORTS:
        return
    source_endpoint = endpoint_for(endpoints, source_address)
    destination_endpoint = endpoint_for(endpoints, dest_address)
    if not source_endpoint or not destination_endpoint:
        return
    namespaces = {
        source_endpoint.get("namespace", ""),
        destination_endpoint.get("namespace", ""),
    }
    if not namespaces & NAMESPACES:
        return
    key = (
        source_address,
        source_port,
        dest_address,
        dest_port,
        protocol,
        reverse,
    )
    if key in seen:
        return
    seen.add(key)
    source = {"address": source_address, "endpoint": source_endpoint}
    destination = {"address": dest_address, "endpoint": destination_endpoint}
    record = build_record(
        source,
        destination,
        source_port,
        dest_port,
        protocol,
        packets,
        bytes_count,
        reverse,
    )
    flows.append(record)


def collect_flows(endpoints):
    flows = []
    seen = set()
    try:
        lines = pathlib.Path(CONNTRACK_FILE).read_text().splitlines()
    except OSError as error:
        log("cannot read conntrack: " + str(error))
        return flows
    for line in lines:
        entry = parse_conntrack_line(line)
        if not entry:
            continue
        original = entry["orig"]
        reply = entry["reply"]
        protocol = entry["protocol"]
        source_endpoint = endpoints.get(original["src"])
        destination_endpoint = endpoints.get(original["dst"])
        if not source_endpoint or not destination_endpoint:
            continue
        add_flow(
            flows,
            seen,
            original["src"],
            original["dst"],
            original["sport"],
            original["dport"],
            protocol,
            original["packets"],
            original["bytes"],
            False,
            endpoints,
        )
        if reply["src"] and reply["dst"]:
            add_flow(
                flows,
                seen,
                reply["src"],
                reply["dst"],
                reply["sport"],
                reply["dport"],
                protocol,
                reply["packets"],
                reply["bytes"],
                True,
                endpoints,
            )
        if (
            destination_endpoint.get("type") == "Service"
            and reply["src"]
            and reply["src"] != original["src"]
        ):
            add_flow(
                flows,
                seen,
                original["src"],
                reply["src"],
                original["sport"],
                reply["sport"],
                protocol,
                original["packets"],
                original["bytes"],
                False,
                endpoints,
            )
    return flows


def push_flows(flows):
    if not flows:
        return
    timestamp = str(time.time_ns())
    streams = {}
    for record in flows:
        labels = labels_for(record)
        key = tuple(sorted(labels.items()))
        stream = streams.setdefault(key, {"stream": labels, "values": []})
        stream["values"].append(
            [timestamp, json.dumps(record, separators=(",", ":"))]
        )
    body = json.dumps({"streams": list(streams.values())}).encode()
    request = urllib.request.Request(
        LOKI_URL,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            if response.status not in (200, 204):
                log("loki returned HTTP " + str(response.status))
    except urllib.error.HTTPError as error:
        log("loki rejected push: HTTP " + str(error.code) + " " + error.read().decode(errors="replace")[:300])
    except Exception as error:
        log("loki push failed: " + str(error))


def main():
    client = KubeClient()
    log(
        "starting netflow collector: loki="
        + LOKI_URL
        + " namespaces="
        + ",".join(sorted(NAMESPACES))
    )
    while True:
        try:
            endpoints, _ = load_metadata(client)
            flows = collect_flows(endpoints)
            push_flows(flows)
            log("published " + str(len(flows)) + " flows")
        except Exception as error:
            log("collection cycle failed: " + str(error))
        if ONCE:
            break
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
