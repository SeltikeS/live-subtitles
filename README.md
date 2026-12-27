# Live Subtitles

Первый этап — локальное сравнение распознавания речи на Windows с NVIDIA GPU.

## Подготовка

В корне проекта в PowerShell 7 создайте окружение Python 3.12 и установите зависимости.

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
```

FFmpeg поставляется в imageio-ffmpeg. Отдельно распакуйте в .tools сборку [whisper.cpp b5907](https://github.com/ggml-org/whisper.cpp/releases/tag/b5907) для Windows x64 CUDA 12.4 с библиотеками. Нужен один whisper-cli.exe.

Разместите локальные модели по следующим путям.

| Путь | Источник и файлы |
|---|---|
| models/small/ | [Systran small](https://huggingface.co/Systran/faster-whisper-small/tree/main) — config.json, model.bin, tokenizer.json, vocabulary.txt |
| models/large-v3/ | [Systran large-v3](https://huggingface.co/Systran/faster-whisper-large-v3/tree/main) — config.json, model.bin, tokenizer.json, vocabulary.json, preprocessor_config.json |
| models/ | [whisper.cpp](https://huggingface.co/ggerganov/whisper.cpp/tree/main) — ggml-small.bin и ggml-large-v3.bin |

## Запуск без сети

```powershell
./fixtures.ps1
./run-tests.ps1 | Format-Table
```

Первый скрипт создаёт или заменяет тестовые файлы ru, en и silence в samples/ с помощью русских и английских голосов Windows SAPI. Второй дополнительно проверяет samples/speech.mov, если он есть. Для одного движка и одной модели выполните ./run-tests.ps1 -Engines cpp -Sizes small. Для произвольного видео с текстовым эталоном в UTF-8 выполните следующую команду.

```powershell
.venv/Scripts/python benchmark.py samples/example.mp4 ru faster small --reference samples/example.txt
```

Параметр auto вместо ru включает определение языка. Скрипт берёт первую аудиодорожку и создаёт временный монофайл PCM 16 кГц. Запускайте на коротких фрагментах. Результаты пакетного запуска, включая расшифровки, хранятся в results/ и заменяются при повторном запуске. Папки samples/ и results/ исключены из Git.

## Метрики

- seconds — время запуска движка, загрузки модели и обработки аудио. Извлечение аудио исключено. Каждый тест запускается в новом процессе, поэтому время не отражает задержку прогретой модели.
- baseline_mib и peak_mib — занятая память всей видеокарты до запуска и максимум по периодическим замерам nvidia-smi. Короткие пики могут быть пропущены.
- wer — доля замен, удалений и вставок слов относительно длины эталона. Регистр и пунктуация игнорируются, ё приравнивается к е. Без эталона значение отсутствует.
- Для тишины ожидается пустой текст. В синтетических роликах между фразами восемь секунд тишины. Проверка текста не измеряет точность таймкодов.
