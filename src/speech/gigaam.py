"""GigaAM speech recognition with explicit CPU and NVIDIA variants."""
from pathlib import Path

from .runtime import configure_cuda


class GigaAM:
    def __init__(self, cuda=False):
        folder = Path("models/gigaam")
        filename = "v3_e2e_ctc.onnx" if cuda else "v3_e2e_ctc.int8.onnx"
        if not (folder / filename).is_file():
            raise ValueError(f"Загрузите GigaAM {'CUDA' if cuda else 'CPU'} на вкладке «Модели».")
        if cuda:
            configure_cuda()
        try:
            import onnx_asr
        except ImportError as error:
            raise ValueError("Для GigaAM обновите зависимости через install.cmd.") from error
        import onnxruntime as rt
        provider = "CUDAExecutionProvider" if cuda else "CPUExecutionProvider"
        if provider not in rt.get_available_providers():
            raise RuntimeError("Установите GigaAM CUDA в «Модели» и перезапустите программу.")
        options = rt.SessionOptions()
        options.log_severity_level = 3
        self.backend = onnx_asr.load_model("gigaam-v3-e2e-ctc", path=folder,
            quantization=None if cuda else "int8", providers=[provider], sess_options=options)
        if cuda:
            session = self.backend.asr._model
            if provider not in session.get_providers():
                raise RuntimeError("CUDA не запустилась. Проверьте драйвер NVIDIA или выберите GigaAM CPU.")
            session.disable_fallback()

    def recognize(self, audio, language):
        return self.backend.recognize(audio).strip()
