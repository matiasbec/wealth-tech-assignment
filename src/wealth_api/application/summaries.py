from collections.abc import AsyncGenerator

from wealth_api.application.ports import DocumentSummarizer


def stream_summary(
    summarizer: DocumentSummarizer, content: str, *, detailed: bool = False
) -> AsyncGenerator[str, None]:
    word_count = len(content.split())
    if word_count <= 150:
        detailed = False
        target = max(1, word_count * 30 // 100)
    elif detailed:
        target = min(400, word_count * 40 // 100)
    else:
        target = min(120, word_count * 20 // 100)

    return summarizer.stream(content, max_words=target, detailed=detailed)
