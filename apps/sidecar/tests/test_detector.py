import pytest

from app.qa.detector import is_question, question_score


@pytest.mark.parametrize(
    "text",
    [
        "Vậy em sẽ thiết kế cache cho API đặt hàng như thế nào?",
        "Tại sao em chọn PostgreSQL thay vì MongoDB",
        "Em đã từng làm việc với Docker chưa",
        "Em có thể giải thích CAP theorem không",
        "Cho anh biết điểm mạnh của em",
        "How would you scale this service to ten million users",
        "Can you walk me through your last project?",
        "Tell me about a time you disagreed with your manager",
    ],
)
def test_US_05_detects_questions(text):
    assert is_question(text), (text, question_score(text))


@pytest.mark.parametrize(
    "text",
    [
        "Hôm nay chúng ta sẽ bàn về kế hoạch sprint tiếp theo.",
        "Vâng ạ",
        "ừ ok",
        "I think the deployment went well yesterday.",
        "Hệ thống hiện tại xử lý khoảng hai nghìn đơn mỗi ngày.",
    ],
)
def test_US_05_ignores_statements(text):
    assert not is_question(text), (text, question_score(text))
