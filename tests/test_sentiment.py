"""Test sentiment analysis functionality."""

import pytest
from unittest.mock import Mock, patch
from src.eep.sentiment import SentimentAnalyzer, analyze_message, SentimentResult


class TestSentimentAnalyzer:
    """Test cases for SentimentAnalyzer class."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.analyzer = SentimentAnalyzer()
    
    def test_preprocess_text_basic(self):
        """Test basic text preprocessing."""
        text = "Hello world! This is a test."
        processed, emojis = self.analyzer.preprocess_text(text)
        
        assert processed == "hello world! this is a test."
        assert emojis == []
    
    def test_preprocess_text_with_emojis(self):
        """Test preprocessing with emoji extraction."""
        text = "Great work! :thumbsup: :fire: Looking good :100:"
        processed, emojis = self.analyzer.preprocess_text(text)
        
        assert "thumbsup" in emojis
        assert "fire" in emojis
        assert "100" in emojis
        assert ":thumbsup:" not in processed
        assert ":fire:" not in processed
    
    def test_preprocess_text_with_urls(self):
        """Test preprocessing removes URLs."""
        text = "Check this out: https://example.com/path?param=value"
        processed, emojis = self.analyzer.preprocess_text(text)
        
        assert "https://example.com" not in processed
        assert "check this out" in processed
    
    def test_preprocess_text_with_mentions(self):
        """Test preprocessing removes user mentions."""
        text = "Hey <@U123456789> can you help with this?"
        processed, emojis = self.analyzer.preprocess_text(text)
        
        assert "<@U123456789>" not in processed
        assert "hey" in processed
        assert "can you help" in processed
    
    def test_preprocess_text_with_code_blocks(self):
        """Test preprocessing removes code blocks."""
        text = "Here's the code: ```python\nprint('hello')\n``` and that's it"
        processed, emojis = self.analyzer.preprocess_text(text)
        
        assert "print('hello')" not in processed
        assert "here's the code" in processed
        assert "and that's it" in processed
    
    def test_analyze_emoji_sentiment_positive(self):
        """Test emoji sentiment analysis with positive emojis."""
        emojis = ["thumbsup", "heart", "fire"]
        score, pos_count, neg_count = self.analyzer.analyze_emoji_sentiment(emojis)
        
        assert score > 0
        assert pos_count > 0
        assert neg_count == 0
    
    def test_analyze_emoji_sentiment_negative(self):
        """Test emoji sentiment analysis with negative emojis."""
        emojis = ["thumbsdown", "angry", "cry"]
        score, pos_count, neg_count = self.analyzer.analyze_emoji_sentiment(emojis)
        
        assert score < 0
        assert pos_count == 0
        assert neg_count > 0
    
    def test_analyze_emoji_sentiment_mixed(self):
        """Test emoji sentiment analysis with mixed emojis."""
        emojis = ["thumbsup", "thumbsdown", "neutral_face"]
        score, pos_count, neg_count = self.analyzer.analyze_emoji_sentiment(emojis)
        
        # Should have both positive and negative counts
        assert pos_count > 0
        assert neg_count > 0
    
    def test_analyze_emoji_sentiment_unknown(self):
        """Test emoji sentiment analysis with unknown emojis."""
        emojis = ["unknown_emoji", "fake_emoji"]
        score, pos_count, neg_count = self.analyzer.analyze_emoji_sentiment(emojis)
        
        assert score == 0.0
        assert pos_count == 0
        assert neg_count == 0
    
    def test_analyze_vader_positive(self):
        """Test VADER analysis with positive text."""
        text = "I love this project! It's absolutely amazing and wonderful!"
        score = self.analyzer.analyze_vader(text)
        
        assert score > 0.5
    
    def test_analyze_vader_negative(self):
        """Test VADER analysis with negative text."""
        text = "This is terrible! I hate it and it's completely awful!"
        score = self.analyzer.analyze_vader(text)
        
        assert score < -0.5
    
    def test_analyze_vader_neutral(self):
        """Test VADER analysis with neutral text."""
        text = "This is a regular meeting about project status."
        score = self.analyzer.analyze_vader(text)
        
        assert -0.2 <= score <= 0.2
    
    def test_analyze_vader_empty(self):
        """Test VADER analysis with empty text."""
        score = self.analyzer.analyze_vader("")
        assert score == 0.0
        
        score = self.analyzer.analyze_vader("   ")
        assert score == 0.0
    
    def test_analyze_single_message_positive(self):
        """Test complete analysis of positive message."""
        text = "Great job team! :thumbsup: This looks fantastic!"
        result = self.analyzer.analyze(text)
        
        assert isinstance(result, SentimentResult)
        assert result.final_score > 0
        assert result.final_label == "pos"
        assert result.vader_score > 0
        assert result.emoji_pos_count > 0
        assert result.processed_text is not None
    
    def test_analyze_single_message_negative(self):
        """Test complete analysis of negative message."""
        text = "This is broken :thumbsdown: and causing major issues!"
        result = self.analyzer.analyze(text)
        
        assert isinstance(result, SentimentResult)
        assert result.final_score < 0
        assert result.final_label == "neg"
        assert result.vader_score < 0
        assert result.emoji_neg_count > 0
    
    def test_analyze_single_message_neutral(self):
        """Test complete analysis of neutral message."""
        text = "The meeting is scheduled for 3pm in the conference room."
        result = self.analyzer.analyze(text)
        
        assert isinstance(result, SentimentResult)
        assert result.final_label == "neu"
        assert -0.2 <= result.final_score <= 0.2
    
    def test_analyze_empty_message(self):
        """Test analysis of empty message."""
        result = self.analyzer.analyze("")
        
        assert isinstance(result, SentimentResult)
        assert result.final_score == 0.0
        assert result.final_label == "neu"
        assert result.processed_text == ""
    
    def test_sentiment_labels(self):
        """Test sentiment label assignment."""
        # Positive
        result = self.analyzer.analyze("Amazing work! :heart:")
        assert result.final_label == "pos"
        
        # Negative  
        result = self.analyzer.analyze("This is terrible :angry:")
        assert result.final_label == "neg"
        
        # Neutral
        result = self.analyzer.analyze("Meeting at 2pm")
        assert result.final_label == "neu"
    
    def test_emoji_sentiment_blending(self):
        """Test that emoji sentiment is properly blended with text sentiment."""
        # Text is neutral but emoji is very positive
        text = "Status update :fire: :100: :heart:"
        result = self.analyzer.analyze(text)
        
        # Should be influenced by positive emojis
        assert result.final_score > result.vader_score
        assert result.emoji_pos_count > 0
    
    def test_analyze_batch_messages(self):
        """Test batch analysis of multiple messages."""
        texts = [
            "Great work team! :thumbsup:",
            "This is broken :thumbsdown:",
            "Meeting at 3pm in room A",
            "Love this feature! :heart:",
            "Having issues with the server :warning:"
        ]
        
        results = self.analyzer.analyze_batch(texts)
        
        assert len(results) == len(texts)
        assert all(isinstance(r, SentimentResult) for r in results)
        
        # Check that we got different sentiment labels
        labels = [r.final_label for r in results]
        assert "pos" in labels
        assert "neg" in labels
        assert "neu" in labels
    
    def test_extract_keywords_simple(self):
        """Test simple keyword extraction."""
        texts = [
            "project status meeting discussion",
            "development team working on features", 
            "testing deployment pipeline issues"
        ]
        
        keywords = self.analyzer.extract_keywords(texts, top_k=5)
        
        assert len(keywords) <= 5
        assert all(isinstance(kw, str) for kw in keywords)
        # Should contain some relevant terms
        assert any(word in keywords for word in ["project", "team", "development", "testing"])


class TestSentimentModule:
    """Test module-level sentiment functions."""
    
    def test_analyze_message_function(self):
        """Test the analyze_message convenience function."""
        text = "This is a positive message! :smile:"
        result = analyze_message(text)
        
        assert isinstance(result, SentimentResult)
        assert result.final_score > 0
    
    @patch('src.eep.sentiment.get_analyzer')
    def test_analyze_message_uses_singleton(self, mock_get_analyzer):
        """Test that analyze_message uses the singleton analyzer."""
        mock_analyzer = Mock()
        mock_result = SentimentResult(
            final_score=0.5,
            final_label="pos", 
            vader_score=0.4,
            hf_score=None,
            emoji_score=0.1,
            emoji_pos_count=1,
            emoji_neg_count=0,
            processed_text="test",
            keywords=["test"]
        )
        mock_analyzer.analyze.return_value = mock_result
        mock_get_analyzer.return_value = mock_analyzer
        
        result = analyze_message("test message")
        
        mock_get_analyzer.assert_called_once()
        mock_analyzer.analyze.assert_called_once_with("test message")
        assert result == mock_result


class TestSentimentEdgeCases:
    """Test edge cases and error handling."""
    
    def setup_method(self):
        """Set up test fixtures.""" 
        self.analyzer = SentimentAnalyzer()
    
    def test_very_long_text(self):
        """Test analysis of very long text."""
        long_text = "This is a test message. " * 1000
        result = self.analyzer.analyze(long_text)
        
        assert isinstance(result, SentimentResult)
        assert result.processed_text is not None
    
    def test_unicode_text(self):
        """Test analysis of text with unicode characters."""
        text = "Great work! 👍 This is amazing! 🎉 Love it! ❤️"
        result = self.analyzer.analyze(text)
        
        assert isinstance(result, SentimentResult)
        # Should handle unicode emojis
        assert result.processed_text is not None
    
    def test_special_characters(self):
        """Test analysis of text with special characters."""
        text = "Status: OK ✓ Error rate: 0.1% @channel #general"
        result = self.analyzer.analyze(text)
        
        assert isinstance(result, SentimentResult)
        assert result.processed_text is not None
    
    def test_only_emojis(self):
        """Test analysis of message with only emojis."""
        text = ":thumbsup: :heart: :fire:"
        result = self.analyzer.analyze(text)
        
        assert isinstance(result, SentimentResult)
        assert result.emoji_pos_count > 0
        assert result.final_score > 0
    
    def test_mixed_case_emojis(self):
        """Test emoji extraction with mixed case."""
        text = "Great work :THUMBSUP: and :Fire: emoji!"
        processed, emojis = self.analyzer.preprocess_text(text)
        
        # Should extract emojis regardless of case
        assert len(emojis) >= 2
    
    def test_malformed_emoji_codes(self):
        """Test handling of malformed emoji codes."""
        text = "Test :not_an_emoji: and ::: and :thumbsup:"
        processed, emojis = self.analyzer.preprocess_text(text)
        
        # Should handle malformed codes gracefully
        assert "thumbsup" in emojis
        assert "not_an_emoji" in emojis  # Will be extracted even if not in mapping
