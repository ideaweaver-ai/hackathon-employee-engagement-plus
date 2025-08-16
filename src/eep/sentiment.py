"""Sentiment analysis module with VADER, HuggingFace, and emoji support."""

import json
import re
import os
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass
import numpy as np
import emoji
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
from sklearn.feature_extraction.text import TfidfVectorizer

# Optional HuggingFace imports
try:
    from transformers import pipeline, AutoTokenizer, AutoModelForSequenceClassification
    import torch
    HF_AVAILABLE = True
except ImportError:
    HF_AVAILABLE = False

from .config import Config, DEFAULT_EMOJI_SENTIMENT


@dataclass
class SentimentResult:
    """Container for sentiment analysis results."""
    final_score: float  # Final ensemble score [-1, 1]
    final_label: str    # 'pos', 'neu', 'neg'
    vader_score: float  # VADER component score
    hf_score: Optional[float]  # HuggingFace component score
    emoji_score: float  # Emoji component score
    emoji_pos_count: int
    emoji_neg_count: int
    processed_text: str  # Cleaned text used for analysis
    keywords: List[str]  # Extracted keywords


class SentimentAnalyzer:
    """Dual sentiment analyzer with VADER, HuggingFace, and emoji support."""
    
    def __init__(self):
        """Initialize sentiment analyzer components."""
        # VADER analyzer (always available)
        self.vader = SentimentIntensityAnalyzer()
        
        # HuggingFace model (optional)
        self.hf_model = None
        self.hf_tokenizer = None
        if Config.ENABLE_HF_MODEL and HF_AVAILABLE:
            try:
                self._load_hf_model()
            except Exception as e:
                print(f"Warning: Could not load HuggingFace model: {e}")
        
        # Load emoji sentiment mapping
        self.emoji_sentiment = self._load_emoji_sentiment()
        
        # TF-IDF for keyword extraction
        self.tfidf = TfidfVectorizer(
            max_features=100,
            stop_words='english',
            ngram_range=(1, 2),
            min_df=1,
            max_df=0.95
        )
        
        # Compile regex patterns
        self.url_pattern = re.compile(r'http[s]?://(?:[a-zA-Z]|[0-9]|[$-_@.&+]|[!*\\(\\),]|(?:%[0-9a-fA-F][0-9a-fA-F]))+')
        self.code_pattern = re.compile(r'```[\s\S]*?```|`[^`]*`')
        self.mention_pattern = re.compile(r'<@[UW][A-Z0-9]+>')
        self.channel_pattern = re.compile(r'<#[C][A-Z0-9]+\|[^>]+>')
        
    def _load_hf_model(self) -> None:
        """Load HuggingFace sentiment model."""
        model_name = Config.HF_MODEL_NAME
        
        # Check if CUDA is available
        device = 0 if torch.cuda.is_available() else -1
        
        try:
            self.hf_model = pipeline(
                "sentiment-analysis",
                model=model_name,
                device=device,
                return_all_scores=True
            )
            print(f"Loaded HuggingFace model: {model_name} on {'GPU' if device >= 0 else 'CPU'}")
        except Exception as e:
            print(f"Failed to load HuggingFace model: {e}")
            self.hf_model = None
    
    def _load_emoji_sentiment(self) -> Dict[str, float]:
        """Load emoji sentiment mapping from JSON file or use default."""
        emoji_file = os.path.join(Config.DATA_DIR, "emoji_sentiment.json")
        
        try:
            with open(emoji_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            print(f"Using default emoji sentiment mapping (could not load {emoji_file})")
            return DEFAULT_EMOJI_SENTIMENT
    
    def preprocess_text(self, text: str) -> Tuple[str, List[str]]:
        """Preprocess text and extract emojis."""
        if not text:
            return "", []
        
        # Extract emojis before removing them
        extracted_emojis = []
        
        # Handle Unicode emojis
        for char in text:
            if char in emoji.EMOJI_DATA:
                emoji_name = emoji.demojize(char).strip(':')
                extracted_emojis.append(emoji_name)
        
        # Handle Slack-style emoji codes (:emoji_name:)
        slack_emojis = re.findall(r':([a-zA-Z0-9_+-]+):', text)
        extracted_emojis.extend(slack_emojis)
        
        # Clean text
        cleaned = text
        
        # Remove URLs
        cleaned = self.url_pattern.sub(' ', cleaned)
        
        # Remove code blocks
        cleaned = self.code_pattern.sub(' ', cleaned)
        
        # Remove user mentions
        cleaned = self.mention_pattern.sub(' ', cleaned)
        
        # Remove channel mentions  
        cleaned = self.channel_pattern.sub(' ', cleaned)
        
        # Remove emoji codes
        cleaned = re.sub(r':[a-zA-Z0-9_+-]+:', ' ', cleaned)
        
        # Remove Unicode emojis
        cleaned = emoji.replace_emoji(cleaned, ' ')
        
        # Clean up whitespace
        cleaned = ' '.join(cleaned.split())
        
        return cleaned.lower(), extracted_emojis
    
    def analyze_emoji_sentiment(self, emojis: List[str]) -> Tuple[float, int, int]:
        """Analyze sentiment of emojis."""
        if not emojis:
            return 0.0, 0, 0
        
        scores = []
        pos_count = 0
        neg_count = 0
        
        for emoji_name in emojis:
            score = self.emoji_sentiment.get(emoji_name, 0.0)
            scores.append(score)
            
            if score > 0.2:
                pos_count += 1
            elif score < -0.2:
                neg_count += 1
        
        # Average emoji sentiment
        avg_score = np.mean(scores) if scores else 0.0
        
        return float(avg_score), pos_count, neg_count
    
    def analyze_vader(self, text: str) -> float:
        """Analyze sentiment using VADER."""
        if not text.strip():
            return 0.0
        
        scores = self.vader.polarity_scores(text)
        return scores['compound']  # Returns score in [-1, 1]
    
    def analyze_hf(self, text: str) -> Optional[float]:
        """Analyze sentiment using HuggingFace model."""
        if not self.hf_model or not text.strip():
            return None
        
        try:
            # Get predictions for all labels
            results = self.hf_model(text)[0]  # First (and only) result
            
            # Convert to standardized format
            # Assuming labels are ['NEGATIVE', 'NEUTRAL', 'POSITIVE'] or similar
            pos_score = 0.0
            neg_score = 0.0
            neu_score = 0.0
            
            for result in results:
                label = result['label'].upper()
                score = result['score']
                
                if 'POS' in label:
                    pos_score = score
                elif 'NEG' in label:
                    neg_score = score
                else:  # NEUTRAL or other
                    neu_score = score
            
            # Convert to [-1, 1] scale
            # Weighted combination: positive contributes positively, negative negatively
            final_score = pos_score - neg_score
            
            return float(np.clip(final_score, -1.0, 1.0))
            
        except Exception as e:
            print(f"HuggingFace analysis error: {e}")
            return None
    
    def extract_keywords(self, texts: List[str], top_k: int = 5) -> List[str]:
        """Extract top keywords from a collection of texts using TF-IDF."""
        if not texts or not any(text.strip() for text in texts):
            return []
        
        try:
            # Filter out empty texts
            valid_texts = [text for text in texts if text.strip()]
            if not valid_texts:
                return []
            
            # Fit and transform
            tfidf_matrix = self.tfidf.fit_transform(valid_texts)
            feature_names = self.tfidf.get_feature_names_out()
            
            # Get mean TF-IDF scores
            mean_scores = np.mean(tfidf_matrix.toarray(), axis=0)
            
            # Get top keywords
            top_indices = np.argsort(mean_scores)[::-1][:top_k]
            keywords = [feature_names[i] for i in top_indices if mean_scores[i] > 0]
            
            return keywords
            
        except Exception as e:
            print(f"Keyword extraction error: {e}")
            return []
    
    def analyze(self, text: str) -> SentimentResult:
        """Perform complete sentiment analysis on a single message."""
        # Preprocess text and extract emojis
        processed_text, emojis = self.preprocess_text(text)
        
        # Analyze emoji sentiment
        emoji_score, emoji_pos, emoji_neg = self.analyze_emoji_sentiment(emojis)
        
        # Analyze text sentiment
        vader_score = self.analyze_vader(processed_text)
        hf_score = self.analyze_hf(processed_text) if processed_text else None
        
        # Ensemble scoring
        if hf_score is not None:
            # Weighted combination: 60% HF, 40% VADER
            text_score = 0.6 * hf_score + 0.4 * vader_score
        else:
            text_score = vader_score
        
        # Blend text and emoji sentiment: 85% text, 15% emoji
        final_score = 0.85 * text_score + 0.15 * emoji_score
        
        # Ensure score is in [-1, 1]
        final_score = float(np.clip(final_score, -1.0, 1.0))
        
        # Determine label
        if final_score > 0.2:
            final_label = "pos"
        elif final_score < -0.2:
            final_label = "neg"
        else:
            final_label = "neu"
        
        # Extract keywords (for single message, just return important words)
        keywords = []
        if processed_text:
            # Simple keyword extraction for single message
            words = processed_text.split()
            # Filter out very short words and common words
            keywords = [w for w in words if len(w) > 3 and w not in {'that', 'this', 'with', 'have', 'will', 'been', 'were', 'they', 'them', 'from', 'what', 'when', 'where', 'would', 'could', 'should'}][:5]
        
        return SentimentResult(
            final_score=final_score,
            final_label=final_label,
            vader_score=vader_score,
            hf_score=hf_score,
            emoji_score=emoji_score,
            emoji_pos_count=emoji_pos,
            emoji_neg_count=emoji_neg,
            processed_text=processed_text,
            keywords=keywords
        )
    
    def analyze_batch(self, texts: List[str]) -> List[SentimentResult]:
        """Analyze sentiment for a batch of texts."""
        results = []
        
        for text in texts:
            result = self.analyze(text)
            results.append(result)
        
        # Extract keywords from the entire batch
        processed_texts = [r.processed_text for r in results if r.processed_text]
        if processed_texts:
            batch_keywords = self.extract_keywords(processed_texts, top_k=10)
            
            # Distribute keywords to results (simple approach)
            for result in results:
                if result.processed_text:
                    # Find keywords that appear in this message
                    message_keywords = [kw for kw in batch_keywords 
                                      if kw in result.processed_text]
                    result.keywords = message_keywords[:5]
        
        return results


# Global analyzer instance
_analyzer: Optional[SentimentAnalyzer] = None


def get_analyzer() -> SentimentAnalyzer:
    """Get global sentiment analyzer instance (singleton)."""
    global _analyzer
    if _analyzer is None:
        _analyzer = SentimentAnalyzer()
    return _analyzer


def analyze_message(text: str) -> SentimentResult:
    """Convenience function to analyze a single message."""
    analyzer = get_analyzer()
    return analyzer.analyze(text)


def analyze_messages(texts: List[str]) -> List[SentimentResult]:
    """Convenience function to analyze multiple messages."""
    analyzer = get_analyzer()
    return analyzer.analyze_batch(texts)
