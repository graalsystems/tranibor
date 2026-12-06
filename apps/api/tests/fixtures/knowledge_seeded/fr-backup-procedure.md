# Procédure de sauvegarde <!-- lang: fr-ok -->

Dernière revue : 2026-02-09. Responsable : l'équipe infrastructure. <!-- lang: fr-ok -->

## Objet <!-- lang: fr-ok -->

Cette procédure décrit comment les sauvegardes sont produites, transportées et conservées. <!-- lang: fr-ok -->

## Chiffrement <!-- lang: fr-ok -->

Chaque sauvegarde doit être chiffrée avant de quitter le centre de données. Les clés de chiffrement des sauvegardes sont conservées dans le coffre-fort numérique. <!-- lang: fr-ok -->

## Sauvegardes mensuelles <!-- lang: fr-ok -->

Une sauvegarde complète est produite le premier dimanche de chaque mois. La période de rétention des sauvegardes mensuelles est de 12 mois. <!-- lang: fr-ok -->

## Copie externe <!-- lang: fr-ok -->

Une copie de chaque sauvegarde mensuelle est envoyée sur un second site, situé à plus de cent kilomètres du premier. <!-- lang: fr-ok -->

## Contrôle <!-- lang: fr-ok -->

L'équipe infrastructure vérifie chaque lundi que les sauvegardes de la semaine se sont terminées sans erreur. <!-- lang: fr-ok -->
