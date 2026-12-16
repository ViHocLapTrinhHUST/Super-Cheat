# SuperCheat — Constitution

Nguyên tắc bất biến. Mọi spec, plan, task và PR phải tuân theo.

1. **Spec là nguồn sự thật.** Code khác spec thì sửa một trong hai trong cùng PR.
2. **Dữ liệu cuộc họp không rời máy**, trừ audio gửi tới STT và prompt gửi tới LLM mà người dùng đã chọn.
3. **Không lưu audio.** Không ghi API key hay transcript vào log.
4. **Mọi lời gọi nhà cung cấp đi qua adapter** có interface chung (`stream(prompt) -> tokens`), để đổi nhà cung cấp mà không sửa nơi gọi.
5. **Câu trả lời phải stream;** không thao tác nào chặn UI quá 100 ms.
6. **Mỗi acceptance criterion có test mang mã của nó** (`US-xx-ACy`). PR thêm AC mà không có test thì không merge.

Tài liệu thiết kế đầy đủ: https://claude.ai/artifact/N68jzPSZ1P5VAUK1Aza5wa
