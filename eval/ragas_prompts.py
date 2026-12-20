"""Vietnamese judge prompts for the Vietnamese RAGAS evaluation set."""

from __future__ import annotations


def vietnamese_response_relevancy():
    from ragas.metrics._answer_relevance import (
        ResponseRelevanceInput, ResponseRelevanceOutput, ResponseRelevancy,
    )

    metric = ResponseRelevancy()
    metric.question_generation.instruction = (
        "Đọc câu trả lời và tạo một câu hỏi bằng tiếng Việt mà câu trả lời đó giải đáp. "
        "Đặt noncommittal=1 chỉ khi câu trả lời né tránh, mơ hồ hoặc không đưa ra thông tin "
        "được hỏi; đặt 0 nếu có câu trả lời cụ thể. Lưu ý về thời điểm áp dụng hoặc "
        "khả năng thay đổi mức phí/lãi suất không làm một câu trả lời cụ thể thành né tránh."
    )
    metric.question_generation.examples = [
        (ResponseRelevanceInput(response="Thư viện mở cửa lúc 8 giờ sáng theo lịch áp dụng từ ngày 01/01. Lịch có thể thay đổi."),
         ResponseRelevanceOutput(question="Thư viện mở cửa lúc mấy giờ?", noncommittal=0)),
        (ResponseRelevanceInput(response="Tôi không biết giờ mở cửa của bảo tàng."),
         ResponseRelevanceOutput(question="Bảo tàng mở cửa lúc mấy giờ?", noncommittal=1)),
    ]
    return metric
