# Règles de journalisation <!-- lang: fr-ok -->

Dernière revue : 2026-01-27. Responsable : l'exploitation. <!-- lang: fr-ok -->

## Principes <!-- lang: fr-ok -->

Chaque application enregistre les connexions, les actions d'administration et les erreurs. Les journaux servent à comprendre un incident et à prouver ce qui s'est passé. <!-- lang: fr-ok -->

## Contenu <!-- lang: fr-ok -->

Les mots de passe et les jetons ne doivent jamais apparaître dans les journaux. Les adresses électroniques sont masquées sauf besoin d'une enquête. <!-- lang: fr-ok -->

## Conservation <!-- lang: fr-ok -->

Les journaux d'application sont conservés 90 jours. Les journaux d'accès aux serveurs suivent la même durée. <!-- lang: fr-ok -->

## Horodatage <!-- lang: fr-ok -->

Tous les serveurs sont synchronisés sur la même source de temps, afin que les journaux de deux machines puissent être comparés. <!-- lang: fr-ok -->

## Accès aux journaux <!-- lang: fr-ok -->

Seules l'exploitation et la cellule sécurité consultent les journaux. Chaque consultation est elle-même tracée. <!-- lang: fr-ok -->
