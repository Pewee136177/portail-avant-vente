"""Contrôles du port publié par Compose, exécutés sur le serveur Ubuntu."""

import http.client
import json
import socket
import sys
import time


def endpoint(address):
    host, _, port = address.strip().rpartition(":")
    return host.strip("[]"), int(port)


def check_port(current):
    config = json.load(sys.stdin)
    port = next(p for p in config["services"]["web"]["ports"] if int(p["target"]) == 8000)
    host, number = port.get("host_ip") or "0.0.0.0", int(port.get("published") or 0)
    if any(endpoint(line) == (host, number) for line in current.splitlines() if line.strip()):
        return
    try:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind((host, number))
    except OSError as exc:
        raise SystemExit(f"Port {host}:{number} indisponible ({exc}). Ajuster AV_BIND ou AV_PORT dans .env puis relancer.")


def wait_for_health(host, port):
    deadline = time.monotonic() + 120
    while True:
        connection = http.client.HTTPConnection(host, port, timeout=3)
        try:
            connection.request("GET", "/sante/", headers={"Host": "127.0.0.1"})
            response = connection.getresponse()
            if response.status == 200 and json.loads(response.read(4096)) == {"service": "disponible"}:
                return
        except (OSError, ValueError, http.client.HTTPException):
            pass
        finally:
            connection.close()
        if time.monotonic() >= deadline:
            raise SystemExit(f"Le portail ne répond pas sur {host}:{port}/sante/. Consulter les journaux Compose de db, migrate et web.")
        time.sleep(2)


if __name__ == "__main__":
    action, address = sys.argv[1:]
    if action == "verifier-port":
        check_port(address)
    else:
        host, port = endpoint(address.splitlines()[0])
        host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
        if action == "attendre":
            wait_for_health(host, port)
        elif action == "afficher":
            host = f"[{host}]" if ":" in host else host
            print(f"Portail prêt sur le serveur : http://{host}:{port}")
            print(f"Depuis ton PC : ssh -N -L {port}:{host}:{port} utilisateur@serveur")
            print(f"Puis ouvrir http://localhost:{port} sur le PC.")
