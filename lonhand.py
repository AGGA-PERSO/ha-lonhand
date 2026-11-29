#!/usr/bin/env python3
"""Pilote une carte relais LonHand (USR-IOT) par le protocole TCP natif.

Usage : python3 lonhand.py <ip> <canal> <on|off> [mot_de_passe] [port]
Exemple : python3 lonhand.py 192.168.1.50 3 on admin

Protocole (rétro-ingénierie publiée sur le forum openHAB, testée sur USR-R16-T) :
  - connexion TCP sur le port 8899
  - envoi du mot de passe suivi de CRLF
  - trame : 55 AA 00 03 00 <état> <canal> <somme>
      état : 02 = marche, 01 = arrêt
      somme : somme des octets 2 à 6, sur un octet
"""
import socket
import sys


def envoyer(ip: str, canal: int, etat: str, mot_de_passe: str = "admin", port: int = 8899) -> None:
    code = {"on": 0x02, "off": 0x01}[etat]
    corps = bytes([0x00, 0x03, 0x00, code, canal])
    trame = b"\x55\xAA" + corps + bytes([sum(corps) & 0xFF])

    with socket.create_connection((ip, port), timeout=5) as s:
        s.sendall(mot_de_passe.encode() + b"\r\n")
        s.recv(256)          # réponse à la connexion (ignorée)
        s.sendall(trame)
        s.settimeout(2)
        try:
            reponse = s.recv(256)
            print(reponse.hex(" "))
        except socket.timeout:
            print("pas de réponse (commande envoyée)")


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    envoyer(
        sys.argv[1],
        int(sys.argv[2]),
        sys.argv[3].lower(),
        sys.argv[4] if len(sys.argv) > 4 else "admin",
        int(sys.argv[5]) if len(sys.argv) > 5 else 8899,
    )
