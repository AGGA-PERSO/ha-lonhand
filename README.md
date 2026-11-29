# Volets LonHand dans Home Assistant

## Installation

1. Copier `custom_components/lonhand/` dans `<config HA>/custom_components/lonhand/`.
2. Ajouter le contenu de `configuration_exemple.yaml` à `configuration.yaml`
   (s'il existe déjà une clé `cover:`, ajouter seulement le bloc `- platform: lonhand`).
3. Redémarrer Home Assistant.
4. Faire une ouverture ou fermeture complète de chaque volet pour initialiser sa position.

## Fonctionnement

- Le relais reste activé pendant le temps de montée ou de descente + 2 s pour une course complète.
- Les deux relais d'un volet sont coupés avant tout démarrage, avec 1 s de pause en cas d'inversion.
- La position est estimée d'après le temps.
- Au démarrage et à l'arrêt de Home Assistant, tous les relais configurés sont coupés.

## Calibrage

Chaque volet a deux réglages, « temps de montée » et « temps de descente » (entités `number`).
`travel_time` n'est que leur valeur initiale ; la valeur réglée dans l'interface est conservée.

1. Fermer complètement le volet.
2. Lancer l'ouverture et chronométrer jusqu'à l'arrêt du moteur en haut.
3. Saisir ce temps dans « temps de montée ».
4. Lancer la fermeture, chronométrer, saisir dans « temps de descente ».

Si le temps réel dépasse le réglage de plus de 2 s, le relais se coupe avant la fin :
augmenter d'abord le réglage (40 s par exemple), puis chronométrer.

## Limites

- Les mouvements lancés depuis l'application LonHand ne sont pas vus par Home Assistant.
- Si Home Assistant plante ou perd le réseau pendant un mouvement, le relais reste activé :
  le moteur ne s'arrête alors que grâce à ses fins de course.
- Ne pas piloter un même volet depuis l'application et Home Assistant en même temps :
  l'application ne respecte pas forcément le verrouillage montée/descente.
