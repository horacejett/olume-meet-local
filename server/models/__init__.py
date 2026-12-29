"""数据模型"""
from .user import User
from .meeting import Meeting
from .meeting_speaker import MeetingSpeaker
from .audio_file import AudioFile
from .focus_segment import FocusSegment
from .transcript_segment import TranscriptSegment
from .transcript_segment_history import TranscriptSegmentHistory
from .meeting_keyword import MeetingKeyword
from .meeting_summary import MeetingSummary
from .summary_template import SummaryTemplate
from .meeting_text_chunk import MeetingTextChunk
from .token_blocklist import TokenBlocklist
from .channel_config import ChannelConfig
from .voiceprint_setting import VoiceprintSetting, SpeakerProfile
from .folio_offline_record import FolioOfflineRecord

__all__ = [
    'User',
    'Meeting',
    'MeetingSpeaker',
    'AudioFile',
    'FocusSegment',
    'TranscriptSegment',
    'TranscriptSegmentHistory',
    'MeetingKeyword',
    'MeetingSummary',
    'SummaryTemplate',
    'MeetingTextChunk',
    'TokenBlocklist',
    'ChannelConfig',
    'VoiceprintSetting',
    'SpeakerProfile',
    'FolioOfflineRecord',
]
