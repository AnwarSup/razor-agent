"""Trigger-based skill matching engine."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from razor.skills.loader import SkillDefinition


class TriggerMatcher:
    """Matches user input against skill triggers using multiple scoring strategies.

    Scoring combines:
    - Substring match: does a trigger phrase appear as a substring?
    - Word overlap: how many trigger words appear in the input?
    - Tag match: do any skill tags appear in the input?
    The final score is max(substring, word_overlap, tag_match), threshold-aware.
    """

    def score_match(self, user_input: str, skill: SkillDefinition) -> float:
        """Score how well user_input matches a skill's triggers and tags.

        Args:
            user_input: Raw user input text.
            skill: The SkillDefinition to match against.

        Returns:
            Float score in [0.0, 1.0]. Returns 0 if below skill's confidence_threshold.
        """
        if not user_input or not user_input.strip():
            return 0.0

        text = user_input.lower().strip()

        substring_score = self._substring_score(text, skill)
        word_overlap_score = self._word_overlap_score(text, skill)
        tag_match_score = self._tag_match_score(text, skill)

        raw_score = max(substring_score, word_overlap_score, tag_match_score)

        # Threshold gate: return 0 if below skill's confidence threshold
        if raw_score < skill.confidence_threshold:
            return 0.0

        return raw_score

    def _substring_score(self, text: str, skill: SkillDefinition) -> float:
        """Score based on whether any trigger phrase appears as a substring.

        Args:
            text: Lowercased user input.
            skill: Skill to match.

        Returns:
            Best match score in [0.0, 1.0].
        """
        best = 0.0
        for trigger in skill.triggers:
            trigger_lower = trigger.lower().strip()
            if not trigger_lower:
                continue
            if trigger_lower in text:
                # Longer triggers are more specific → higher score
                specificity = min(len(trigger_lower.split()) / 5.0, 1.0)
                score = 0.6 + 0.4 * specificity
                best = max(best, score)
        return min(best, 1.0)

    def _word_overlap_score(self, text: str, skill: SkillDefinition) -> float:
        """Score based on word-level overlap between input and triggers.

        Args:
            text: Lowercased user input.
            skill: Skill to match.

        Returns:
            Best overlap score in [0.0, 1.0].
        """
        text_words = set(text.split())
        if not text_words:
            return 0.0

        best = 0.0
        for trigger in skill.triggers:
            trigger_words = set(trigger.lower().split())
            if not trigger_words:
                continue
            overlap = text_words & trigger_words
            if overlap:
                # Jaccard-like: overlap / union, but biased toward trigger coverage
                trigger_coverage = len(overlap) / len(trigger_words)
                input_coverage = len(overlap) / len(text_words)
                score = 0.5 * trigger_coverage + 0.5 * input_coverage
                best = max(best, score)
        return min(best, 1.0)

    def _tag_match_score(self, text: str, skill: SkillDefinition) -> float:
        """Score based on tag presence in user input.

        Args:
            text: Lowercased user input.
            skill: Skill to match.

        Returns:
            Tag match score in [0.0, 1.0].
        """
        if not skill.tags:
            return 0.0

        text_words = set(text.split())
        matched = sum(1 for tag in skill.tags if tag.lower() in text or tag.lower() in text_words)
        if matched == 0:
            return 0.0
        # More tag matches → higher score, but capped
        return min(0.5 + 0.15 * matched, 1.0)
