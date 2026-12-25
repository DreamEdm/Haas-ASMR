$ErrorActionPreference='Stop'
Copy-Item src\worker.cpp $b\gguf\src
$code=Get-Content "$b\gguf\src\decoder.cpp" -Raw
$code=$code.Replace('labels.push_back(label);','labels.push_back(label); ::emitted(label,label_time,duration);')
"void emitted(int,int,int);`n$code" | Set-Content "$b\gguf\src\events.cpp" -Encoding utf8
Push-Location -LiteralPath "$b\gguf\src"
try { $diff=git diff --no-index -- decoder.cpp events.cpp
 if($LASTEXITCODE -ne 1){throw 'No expected decoder patch'}
}finally{Pop-Location}
$diff | Set-Content patches\events.diff -Encoding utf8
$cm=Get-Content upstream\Haas-ASR\ondevice\gguf\CMakeLists.txt -Raw
$cm+="`nadd_executable(haas-worker src/worker.cpp src/model.cpp src/mel.cpp src/encoder.cpp src/events.cpp src/boosting.cpp src/live.cpp src/tokenizer.cpp src/wav.cpp src/npy.cpp)
target_link_libraries(haas-worker PRIVATE ggml)
haas_target_options(haas-worker)"
$cm | Set-Content $b\gguf\CMakeLists.txt
cmake -S "$b\gguf" -B "$b\build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA_FA=OFF -DHAAS_GGUF_CUDA=ON "-DCMAKE_CUDA_ARCHITECTURES=75-real;80-real;86-real;89-real;89-virtual" -DGGML_NATIVE=OFF -DGGML_CCACHE=OFF
if($LASTEXITCODE){throw 'CMake configure failed'}
cmake --build "$b\build" -j 3
if($LASTEXITCODE){throw 'CMake build failed'}
ctest --test-dir "$b\build" --output-on-failure
if($LASTEXITCODE){throw 'CUDA build failed'}
Copy-Item $b\build\haas-worker.exe bin
Copy-Item $b\build\haas-gguf.exe tests\baseline-cuda.exe


