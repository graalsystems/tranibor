# SPDX-License-Identifier: Apache-2.0
# lang: fr-ok-file — the server's French catalogue of notices (ADR 0376); everything else is English.
"""The words of a notice in the language of whoever reads it (ADR 0376).

A notice is built and stored in English, the reference. Its words are changed where it leaves, to the
organisation's default language (`settings["language"]`, the one its console speaks to who chose none,
ADR 0241): a title by its kind, a fixed line by its own words, a line that holds values by its key and
those values. Anything without a translation is told in English."""

from __future__ import annotations

from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.restricted import WITHHELD

from ..db.models import Membership, Organization

FRENCH: Final = "fr"

#: A notice's title, by its kind: the personal notices', then what differs for Web Push.
TITLES_FR: Final = {
    "human_step": "Une étape vous attend",  # lang: fr-ok
    "human_step_reminder": "Une étape vous attend toujours",  # lang: fr-ok
    "artifact_handed_over": "Un artefact est désormais le vôtre",  # lang: fr-ok
    "artifact_shared": "Un artefact a été partagé avec vous",  # lang: fr-ok
    "no_administrator_left": "Une organisation n'a plus d'administrateur",  # lang: fr-ok
    "last_administrator_kept": "Un doute sur le dernier administrateur d'une organisation",  # lang: fr-ok
    "dependency_abandoned": "Un travail ne démarrera pas tout seul",  # lang: fr-ok
    "artifact_version_ready": "Une nouvelle version est prête à publier",  # lang: fr-ok
    "automation_failed": "Une exécution de votre automatisation a échoué",  # lang: fr-ok
    "automation_stopped": "La planification de votre automatisation s'est arrêtée",  # lang: fr-ok
    "automation_suspended": "Un administrateur a suspendu votre automatisation",  # lang: fr-ok
    "automation_resumed": "Un administrateur a relancé votre automatisation",  # lang: fr-ok
    "automation_agreement_ending": "Votre accord à une automatisation prend bientôt fin",  # lang: fr-ok
    "batch_proposed": "Votre automatisation propose des écritures",  # lang: fr-ok
    "batch_expiring": "Les écritures de votre automatisation expirent demain",  # lang: fr-ok
    "code_session_expired": "Votre session de code est terminée",  # lang: fr-ok
    "run_stale": "Une exécution de votre espace a été arrêtée",  # lang: fr-ok
    "work_stopped": "Votre travail s'est arrêté sur une erreur",  # lang: fr-ok
    "agent_promotion_asked": "La promotion d'un agent attend votre décision",  # lang: fr-ok
    "agent_promotion_accepted": "La promotion de votre agent a été acceptée",  # lang: fr-ok
    "agent_promotion_refused": "La promotion de votre agent a été refusée",  # lang: fr-ok
    "model_requested": "Un modèle a été demandé",  # lang: fr-ok
    "model_request_decided": "Votre demande de modèle a reçu une réponse",  # lang: fr-ok
    "account_ending": "Un de vos comptes connectés prend bientôt fin",  # lang: fr-ok
    "several": "Plusieurs choses vous attendent",  # lang: fr-ok
    "test": "Avis d'essai",  # lang: fr-ok
}
PUSH_TITLES_FR: Final = {
    "human_step": "Une étape attend votre décision",  # lang: fr-ok
    "governed_action": "Une action attend votre approbation",  # lang: fr-ok
    "conversation_action": "Un assistant propose une modification",  # lang: fr-ok
    "launch": "Un assistant propose un lancement",  # lang: fr-ok
    "event_proposal": "Un événement propose de démarrer un travail",  # lang: fr-ok
    "several": "Plusieurs choses vous attendent",  # lang: fr-ok
    "runner_waiting": "Des exécutions attendent votre runner",  # lang: fr-ok
    "app_decisions": "Des décisions vous attendent dans une application",  # lang: fr-ok
    "phone_outbox": "Des messages attendent d'être envoyés depuis votre téléphone",  # lang: fr-ok
    "test": "Notification d'essai",  # lang: fr-ok
}
#: What a step asks (`notice_steps.ASKS`), the words before it in a reminder, and its facts' labels.
ASKS_FR: Final = {
    "move": "À approuver : le passage à {state}",  # lang: fr-ok
    "task": "À faire : {task}",  # lang: fr-ok
    "choice": "À choisir : la suite à donner",  # lang: fr-ok
    "blocked": "À débloquer : une étape attend votre décision",  # lang: fr-ok
    "question": "À répondre : la question d'un agent",  # lang: fr-ok
    "scope": "À approuver : des changements dans d'autres fichiers",  # lang: fr-ok
    "capability": "À approuver : un outil qui manque à un agent",  # lang: fr-ok
}
STILL_FR: Final = "Toujours en attente · {ask}"  # lang: fr-ok
FACTS_FR: Final = {"item": "Ticket", "due": "Réponse attendue avant"}  # lang: fr-ok
#: A title that differs from its kind's, by the key its line carries in `words`.
KEY_TITLES_FR: Final = {
    "version_ready_unread": "Une nouvelle version est prête",  # lang: fr-ok
    "version_ready_unread_check_failed": "Une nouvelle version est prête",  # lang: fr-ok
}
#: A line that is the same for every notice of its sort, by its English words.
LINES_FR: Final = {
    "Open the app to send": "Ouvrez l'application pour envoyer",  # lang: fr-ok
    WITHHELD: "Détails masqués : ouvrez la console",  # lang: fr-ok
    "Open it in the console to read its published version.": (
        "Ouvrez-le dans la console pour lire sa version publiée."  # lang: fr-ok
    ),
    "Open it in the console to read what went wrong and run it again.": (
        "Ouvrez-la dans la console pour lire ce qui a échoué et la relancer."  # lang: fr-ok
    ),
    "Open it in the console to read why, and set the schedule again once settled.": (
        "Ouvrez-la dans la console pour lire pourquoi, puis reprogrammez-la une fois réglé."  # lang: fr-ok
    ),
    "Nothing runs on its schedule. Open it in the console to read why.": (
        "Rien ne s'exécute selon sa planification. "  # lang: fr-ok
        "Ouvrez-la dans la console pour lire pourquoi."  # lang: fr-ok
    ),
    "Its schedule goes on as you set it. Open it in the console to check it.": (
        "Sa planification continue comme vous l'avez réglée. "  # lang: fr-ok
        "Ouvrez-la dans la console pour la vérifier."  # lang: fr-ok
    ),
    "Renew it in the console to keep its scheduled runs going.": (
        "Renouvelez-le dans la console pour que ses exécutions planifiées continuent."  # lang: fr-ok
    ),
    "Nothing is written until you confirm them in the console.": (
        "Rien n'est écrit tant que vous ne les confirmez pas dans la console."  # lang: fr-ok
    ),
    "Confirm them in the console today, or they expire unwritten.": (
        "Confirmez-les aujourd'hui dans la console, sinon elles expirent sans être écrites."  # lang: fr-ok
    ),
    "Open it in the console to read the agent, then accept or refuse it.": (
        "Ouvrez-la dans la console pour lire l'agent, puis acceptez-la ou refusez-la."  # lang: fr-ok
    ),
    "Open it in the console to see where it is shared now.": (
        "Ouvrez-le dans la console pour voir où il est partagé désormais."  # lang: fr-ok
    ),
    "Open it in the console to read why.": "Ouvrez-la dans la console pour lire pourquoi.",  # lang: fr-ok
    "Personal notices reach you on this channel.": (
        "Vos avis personnels vous parviennent par ce canal."  # lang: fr-ok
    ),
    "Notifications work on this device": "Les notifications fonctionnent sur cet appareil",  # lang: fr-ok
    "Open the console": "Ouvrez la console",
    "in a conversation": "dans une conversation",  # lang: fr-ok
}
#: A line that holds values, by the key its payload carries in `words` with them.
TEMPLATES_FR: Final = {
    "handed_over": (
        "{title} : la personne qui le partageait a quitté l'organisation, "  # lang: fr-ok
        "il est désormais à vous."  # lang: fr-ok
    ),
    "version_ready": (
        "La version {version} de {name} est prête ; ses lecteurs lisent "  # lang: fr-ok
        "encore la version {published}."  # lang: fr-ok
    ),
    "version_ready_check_failed": (
        "La version {version} de {name} est prête ; ses lecteurs lisent "  # lang: fr-ok
        "encore la version {published}. Son contrôle a trouvé des problèmes : "  # lang: fr-ok
        "ouvrez-la avant de vous en servir."  # lang: fr-ok
    ),
    "version_ready_unread": "La version {version} de {name} est prête.",  # lang: fr-ok
    "version_ready_unread_check_failed": (
        "La version {version} de {name} est prête. Son contrôle a trouvé des "  # lang: fr-ok
        "problèmes : ouvrez-la avant de vous en servir."  # lang: fr-ok
    ),
    "code_session_held": (
        "{project} · {item} reste en pause : sa clé et son jeton sont révoqués."  # lang: fr-ok
    ),
    "code_session": "{project} : sa clé et son jeton sont révoqués.",  # lang: fr-ok
    "no_administrator_left": "{organisation} : nommez-en un autre.",  # lang: fr-ok
    "last_administrator_kept": "{organisation} : l'annuaire ne lui donne plus ce rôle, "  # lang: fr-ok
    "qui a été conservé. Faites rétablir son groupe, ou nommez un autre administrateur.",  # lang: fr-ok
    "run_stale": "{item} : rien n'avait avancé depuis {hours} heures.",  # lang: fr-ok
    "work_stopped": "{item} : ouvrez-le et relancez-le.",  # lang: fr-ok
    "model_requested": "{project} : une demande de modèle attend votre décision.",  # lang: fr-ok
    "model_request_approved": "{project} · {model} : approuvée.",  # lang: fr-ok
    "model_request_refused": "{project} · {model} : refusée.",  # lang: fr-ok
    "account_ending": (
        "{connector} : reconnectez-le avant le {day} pour continuer à vous en servir."  # lang: fr-ok
    ),
    "several": "{count} choses vous attendent.",  # lang: fr-ok
    "push_several": "{count} éléments vous attendent",  # lang: fr-ok
    "push_one": "1 élément vous attend",  # lang: fr-ok
    "push_in": "dans {where}",  # lang: fr-ok
    "push_decide": "{count} à décider",  # lang: fr-ok
}


def translated(
    payload: dict[str, Any], language: str | None, *, titles: dict[str, str] = TITLES_FR
) -> dict[str, Any]:
    """The payload as it leaves for a reader of `language`; the English one is returned as it is."""
    if language != FRENCH:
        return payload
    words = payload.get("words") or {}
    line = LINES_FR.get(str(payload.get("line")))
    # A line withheld since the notice was built keeps being withheld, whatever its values said.
    if line is None and words.get("key") in TEMPLATES_FR:
        line = TEMPLATES_FR[words["key"]].format(**words.get("params", {}))
    title = KEY_TITLES_FR.get(str(words.get("key"))) or titles.get(str(payload.get("kind")))
    ask = payload.get("ask")
    if ask:
        title = ASKS_FR[ask["key"]].format(**ask["params"])
        title = STILL_FR.format(ask=title) if ask["reminder"] else title
    return {
        **payload,
        "title": title or payload.get("title"),
        "line": line if line is not None else payload.get("line"),
        **({"labels": FACTS_FR} if payload.get("facts") else {}),
    }


def language_of(organisation: Organization | None) -> str | None:
    return (organisation.settings or {}).get("language") if organisation is not None else None


async def language_of_user(session: AsyncSession, user_id: str) -> str | None:
    """For a message about no one organisation: the language all of the person's share, if they do."""
    rows = await session.execute(
        select(Organization)
        .join(Membership, Membership.org_id == Organization.id)
        .where(Membership.user_id == user_id)
    )
    languages = {language_of(organisation) for organisation in rows.scalars()}
    return languages.pop() if len(languages) == 1 else None
