"""Point d'entrée Windows et PyCharm."""
import argparse
from pathlib import Path
import sys
from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
from deepspace import __version__
from deepspace.gui import Observatory


def main():
    parser=argparse.ArgumentParser(description="DeepSpaceDSP · Observation et relecture")
    parser.add_argument("--simulation",action="store_true",help="Démarrage local sans connexion")
    parser.add_argument("--session",type=Path)
    parser.add_argument("--atelier",type=Path,help="Session de réglage Voyager 1, profil séparé")
    parser.add_argument("--capture-ecran",type=Path)
    parser.add_argument("--quitter-ms",type=int)
    args=parser.parse_args()
    W.QApplication.setAttribute(C.Qt.AA_EnableHighDpiScaling)
    app=W.QApplication(sys.argv[:1])
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    app.setFont(G.QFont("Segoe UI", 9))
    # Simulation.cmd est aussi le point d'entrée de la réception directe.
    # Préparer uniquement la liste, sans ouvrir de flux ni lire les capacités.
    if not (args.atelier or args.session or args.capture_ecran or args.quitter_ms is not None):
        from deepspace.discovery import prewarm
        prewarm()
    window=Observatory(atelier=bool(args.atelier))
    window.show()
    if args.atelier:
        from deepspace.atelier import Workshop
        window.workshop=Workshop(window,args.atelier)
    elif args.session:
        window.replay(args.session)
    if args.capture_ecran:
        C.QTimer.singleShot(2200,lambda:window.grab().save(str(args.capture_ecran)))
    if args.quitter_ms:
        C.QTimer.singleShot(args.quitter_ms,window.close)
    return app.exec_()


if __name__=="__main__":
    sys.exit(main())
