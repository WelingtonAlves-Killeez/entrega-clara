"""Serve the closed beta behind a dedicated HTTPS reverse proxy on the same host."""
import argparse
import os
import re
from pathlib import Path

from app import App
from auth import email_key
from mail_delivery import smtp_sender
from review import MailUnavailable


HOSTNAME = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)


def beta_settings(host, invite_list):
    host = host.strip().lower()
    if len(host) > 253 or not HOSTNAME.fullmatch(host) or host.endswith((".localhost", ".local")):
        raise ValueError("Informe um único domínio HTTPS, sem esquema, caminho ou porta.")
    addresses = [email_key(value) for value in invite_list.split(",")]
    if not addresses or not all(addresses) or len(addresses) > 100:
        raise ValueError("Informe de 1 a 100 e-mails autorizados para a beta.")
    return host, frozenset(addresses)


def beta_app(database, host, invite_list, mailer):
    host, allowed = beta_settings(host, invite_list)

    def send(recipient, code):
        if recipient not in allowed:
            raise MailUnavailable()
        mailer(recipient, code)

    return App(database, send_code=send, public_host=host, beta_allowlist=allowed)


def server_options(port):
    # Backend only. The proxy must terminate TLS and never forward its HTTP listener here.
    return dict(host="127.0.0.1", port=port, url_scheme="https",
                clear_untrusted_proxy_headers=True, threads=4, connection_limit=40,
                channel_timeout=25, cleanup_interval=5, max_request_body_size=96_000,
                max_request_header_size=16_384, expose_tracebacks=False,
                ident="EntregaClara")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="Banco exclusivo da beta, fora do repositório")
    parser.add_argument("--port", type=int, default=8064, help="Porta local, acessível somente ao proxy")
    args = parser.parse_args()
    database = args.db.resolve()
    if database.is_relative_to(Path(__file__).resolve().parent) or not database.parent.is_dir():
        parser.error("Crie antes um diretório de dados fora do repositório.")
    if not 1 <= args.port <= 65535:
        parser.error("A porta deve estar entre 1 e 65535.")
    try:
        from waitress import serve
        app = beta_app(database, os.environ.get("EC_BETA_HOST", ""),
                       os.environ.get("EC_BETA_INVITE_EMAILS", ""), smtp_sender())
    except ImportError:
        parser.exit(1, "Instale as dependências de requirements-beta.txt no ambiente virtual.\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Não foi possível iniciar a beta: {error}\n")
    serve(app, **server_options(args.port))


if __name__ == "__main__":
    main()
