"""Common French first names, to find a name written in the middle of a sentence (Issue #59).

Generic list typed by hand from the most frequent first names in France (INSEE "fichier des
prénoms", open licence, for the idea only: no file was copied). It is **not** built from the
fictitious names of ``src/data/fictive.py``, even if some of them also appear here, because the
most frequent first names are the same ones.

``AMBIGUOUS`` holds the first names that are also ordinary words (colours, plants, adjectives):
they are only masked after a cue ("de Rose", "Bonjour Olive") or when followed by a surname, so
that "la carte rose" or "Olive est un mot" is left alone. Matching is case-sensitive: a first
name must be capitalised ("Rose", not "rose").
"""

from __future__ import annotations

FIRST_NAMES = frozenset(
    """
    Adam Adèle Adrien Agathe Agnès Aimé Alain Alexandra Alexandre Alexis Alice Alicia Alix
    Amandine Amélie Anaïs André Andréa Angélique Anne Annie Anthony Antoine Antonin Arnaud
    Arthur Audrey Augustin Aurélie Aurélien Axel Barbara Basile Baptiste Béatrice Benjamin
    Benoît Bernard Bertrand Bruno Camille Capucine Carine Carole Caroline Catherine Cécile
    Cédric Céline Cédrick Chantal Charles Charlotte Chloé Christelle Christian Christine
    Christophe Claire Claude Clémence Clément Clémentine Colette Corentin Corinne Cyril Damien
    Daniel Danielle David Delphine Denis Diane Dominique Dorian Édouard Éléonore Elisa Élisa
    Élise Élodie Elodie Emeline Émeline Emma Emmanuel Emmanuelle Éric Erwan Esther Étienne
    Eugénie Eva Évelyne Fabien Fabienne Fabrice Fanny Fatima Félix Fernand Flavie Florence
    Florent Florian Francis Françoise François Frédéric Gabriel Gabrielle Gaël Gaëlle Gaëtan
    Gauthier Geneviève Georges Géraldine Gérard Gilbert Gilles Gisèle Guillaume Gustave Guy
    Hélène Henri Hervé Hugo Hugues Ibrahim Inès Irène Isabelle Jacqueline Jacques Jade Jean
    Jeanne Jérémie Jérôme Joël Johan Jonathan Joseph Josette Jules Julie Julien Juliette
    Justine Karim Karine Kévin Laetitia Laura Laure Laurence Laurent Léa Léo Léon Léonie
    Liliane Lilian Lina Linda Loïc Lola Louis Louise Luc Lucas Lucie Lucien Ludovic Lydie
    Magali Maëlle Manon Marc Marcel Margaux Marguerite Maria Marie Marine Marion Marthe
    Martine Mathias Mathieu Mathilde Mathis Matthieu Maurice Maxence Maxime Mélanie Mélissa
    Michel Michèle Mickaël Morgane Mohamed Mohammed Muriel Mylène Nadège Nadia Nadine Natacha
    Nathalie Nathan Nicolas Nicole Noé Noémie Noël Océane Odile Olivia Olivier Rose Olive
    Aurore Prune Iris Fleur Victoire Violette Oscar Pascal Pascale Patrice Patricia Patrick
    Paul Paula Pauline Philippe Pierre Quentin Rachel Raphaël Raymond Rébecca Rémi Rémy Renaud
    René Richard Robert Rodolphe Roger Roland Romain Romane Ronan Sabrina Sacha Salomé Samuel
    Sandrine Sarah Sébastien Serge Sévérine Simon Simone Sofiane Solène Sonia Sophie Stéphane
    Stéphanie Suzanne Sylvain Sylvie Tanguy Théo Théophile Thérèse Thibault Thibaut Thierry
    Thomas Tiphaine Valentin Valérie Vanessa Véronique Victor Victoire Vincent Virginie
    Viviane Yann Yannick Yasmine Yves Yvette Yvonne Zoé
    """.split()
)

AMBIGUOUS = frozenset({"Rose", "Olive", "Aurore", "Prune", "Iris", "Fleur", "Victoire", "Violette"})
