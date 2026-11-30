# Builds libmalo.so — JNI bridge + static llama.cpp for Pocket LOCAL mode.
# Configure (NDK r26+):
#   cmake -B build-arm64 -DLLAMA_SRC=/path/to/llama.cpp \
#         -DCMAKE_TOOLCHAIN_FILE=$ANDROID_NDK_HOME/build/cmake/android.toolchain.cmake \
#         -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-26 -DCMAKE_BUILD_TYPE=Release
cmake_minimum_required(VERSION 3.22)
project(malo_pocket_native CXX C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 17)

# llama.cpp as a STATIC lib inside our .so (no extra shared libs to package).
set(BUILD_SHARED_LIBS OFF CACHE BOOL "" FORCE)
# Cross-compile: never leak host CPU feature flags into the Android build.
set(GGML_NATIVE OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_COMMON   OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_TESTS    OFF CACHE BOOL "" FORCE)
set(LLAMA_BUILD_SWIG     OFF CACHE BOOL "" FORCE)

add_subdirectory(${LLAMA_SRC} ${CMAKE_BINARY_DIR}/llama EXCLUDE_FROM_ALL)

add_library(malo SHARED malo_jni.c)
target_link_libraries(malo PRIVATE llama)
