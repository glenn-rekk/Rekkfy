"""The interface in English, Português, Français and Deutsch."""

LANGS = ("en", "pt", "fr", "de")
LANG_NAMES = {"en": "English", "pt": "Português", "fr": "Français", "de": "Deutsch"}
_lang = ["en"]

# English -> (Português, Français, Deutsch); {placeholders} are kept
TR = {
    "Me": ("Eu", "Moi", "Ich"),
    "Player {n}": ("Jogador {n}", "Joueur {n}", "Spieler {n}"),
    "Enemy": ("Inimigo", "Ennemi", "Gegner"),
    "Enemy {n}": ("Inimigo {n}", "Ennemi {n}", "Gegner {n}"),
    "Fight": ("Luta", "Combat", "Kampf"),
    "Other": ("Outros", "Autres", "Andere"),
    "Waiting for combat": ("Aguardando combate", "En attente de combat", "Warte auf Kampf"),
    "Waiting for game traffic": ("Aguardando tráfego do jogo", "En attente du trafic du jeu", "Warte auf Spieldaten"),
    "Effects": ("Efeitos", "Effets", "Effekte"),
    "No effects right now": ("Nenhum efeito agora", "Aucun effet en ce moment", "Gerade keine Effekte"),
    "No effects in this fight": ("Nenhum efeito nesta luta", "Aucun effet dans ce combat",
                                 "Keine Effekte in diesem Kampf"),
    "You": ("Você", "Vous", "Du"),
    "Party": ("Grupo", "Groupe", "Gruppe"),
    "Enemies": ("Inimigos", "Ennemis", "Gegner"),
    "applied {n}×": ("aplicado {n}×", "appliqué {n}×", "{n}× gewirkt"),
    "Choose": ("Escolher", "Choisir", "Auswählen"),
    "{n} chosen": ("{n} escolhidos", "{n} choisis", "{n} gewählt"),
    "Choose effects": ("Escolher efeitos", "Choisir les effets", "Effekte auswählen"),
    "Only chosen": ("Só escolhidos", "Choisis seuls", "Nur gewählte"),
    "Clear": ("Limpar", "Effacer", "Leeren"),
    "Done": ("Pronto", "Terminé", "Fertig"),
    "Type to search": ("Digite para buscar", "Tapez pour chercher", "Tippen zum Suchen"),
    "No effects found": ("Nenhum efeito encontrado", "Aucun effet trouvé", "Keine Effekte gefunden"),
    "None of the chosen effects": ("Nenhum dos efeitos escolhidos", "Aucun des effets choisis",
                                   "Keiner der gewählten Effekte"),
    "You, Party and Enemies are all off": ("Você, Grupo e Inimigos estão desligados",
                                           "Vous, Groupe et Ennemis sont désactivés",
                                           "Du, Gruppe und Gegner sind alle aus"),
    "Enemy HP bars": ("Barras de HP inimigas", "Barres de PV ennemies", "Gegner-LP-Leisten"),
    "defeated": ("derrotado", "vaincu", "besiegt"),
    "HP not reported": ("HP não informado", "PV non communiqués", "LP nicht gemeldet"),
    "Fire crystal": ("Cristal de fogo", "Cristal de feu", "Feuerkristall"),
    "Ice crystal": ("Cristal de gelo", "Cristal de glace", "Eiskristall"),
    "Thunder crystal": ("Cristal de trovão", "Cristal de foudre", "Donnerkristall"),
    "Wind crystal": ("Cristal de vento", "Cristal de vent", "Windkristall"),
    "Earth crystal": ("Cristal de terra", "Cristal de terre", "Erdkristall"),
    "Ultimate": ("Ultimate", "Ultime", "Ultimative"),
    "Stunned": ("Atordoado", "Étourdi", "Betäubt"),
    "Held by Shutdown": ("Preso pelo Shutdown", "Bloqué par Shutdown", "Von Shutdown gehalten"),
    "Akumu ultimate and stun": ("Ultimate e stun do Akumu", "Ultime et stun d'Akumu", "Akumu: Ulti und Stun"),
    "History": ("Histórico", "Historique", "Verlauf"),
    "No saved fights yet": ("Nenhuma luta salva ainda", "Aucun combat enregistré", "Noch keine Kämpfe gespeichert"),
    "Open folder": ("Abrir pasta", "Ouvrir le dossier", "Ordner öffnen"),
    "Back to live": ("Voltar ao vivo", "Retour au direct", "Zurück zu live"),
    "Could not read that file": ("Não foi possível ler o arquivo", "Impossible de lire ce fichier",
                                 "Datei nicht lesbar"),
    "Settings": ("Configurações", "Paramètres", "Einstellungen"),
    "Language": ("Idioma", "Langue", "Sprache"),
    "Size": ("Tamanho", "Taille", "Größe"),
    "Small": ("Pequeno", "Petit", "Klein"),
    "Medium": ("Médio", "Moyen", "Mittel"),
    "Large": ("Grande", "Grand", "Groß"),
    "Opacity": ("Opacidade", "Opacité", "Deckkraft"),
    "Exact numbers": ("Números exatos", "Nombres exacts", "Exakte Zahlen"),
    "Player names": ("Nomes dos jogadores", "Noms des joueurs", "Spielernamen"),
    "Open my heroes at the start": ("Abrir meus heróis no início", "Ouvrir mes héros au début",
                                    "Meine Helden zu Beginn öffnen"),
    "Effect rows": ("Linhas de efeitos", "Lignes d'effets", "Effektzeilen"),
    "Effect names": ("Nomes dos efeitos", "Noms des effets", "Effektnamen"),
    "Effect icon size": ("Tamanho dos ícones", "Taille des icônes", "Symbolgröße"),
    "Boss kill ends the fight": ("Morte do chefe encerra a luta", "La mort du boss finit le combat",
                                 "Bosstod beendet den Kampf"),
    "Reset after idle": ("Zerar após inatividade", "Réinitialiser si inactif", "Zurücksetzen nach Pause"),
    "Off": ("Desligado", "Désactivé", "Aus"),
    "On": ("Ligado", "Activé", "An"),
    "Start locked": ("Iniciar travado", "Démarrer verrouillé", "Gesperrt starten"),
    "Network adapter": ("Adaptador de rede", "Carte réseau", "Netzwerkadapter"),
    "All": ("Todos", "Toutes", "Alle"),
    "unlock": ("destravar", "déverrouiller", "entsperren"),
    "{k} is used by another program": ("{k} já é usado por outro programa", "{k} est utilisé par un autre programme",
                                       "{k} wird von einem anderen Programm benutzt"),
}


def set_lang(code):
    _lang[0] = code if code in LANGS else "en"


def lang():
    return _lang[0]


def tr(text, **kw):
    if _lang[0] != "en" and text in TR:
        text = TR[text][LANGS.index(_lang[0]) - 1]
    return text.format(**kw) if kw else text
