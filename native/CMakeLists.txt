cmake_minimum_required(VERSION 3.20)
project(timetable_core LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

file(GLOB_RECURSE TT_SOURCES CONFIGURE_DEPENDS
     "${CMAKE_CURRENT_SOURCE_DIR}/src/*.cpp")

set(TT_PUBLIC_INCLUDE "${CMAKE_CURRENT_SOURCE_DIR}/include")

if(ANDROID)
    add_library(timetable_core SHARED
        ${TT_SOURCES}
        "${CMAKE_CURRENT_SOURCE_DIR}/jni/jni_bridge.cpp")
    target_include_directories(timetable_core PUBLIC ${TT_PUBLIC_INCLUDE})
    target_compile_options(timetable_core PRIVATE
        -finput-charset=UTF-8 -fexec-charset=UTF-8 -fvisibility=hidden -O2)
    target_link_libraries(timetable_core PRIVATE log)
    set_target_properties(timetable_core PROPERTIES OUTPUT_NAME "timetable_core")
elseif(WIN32)
    add_library(timetable_core SHARED ${TT_SOURCES})
    target_include_directories(timetable_core PUBLIC ${TT_PUBLIC_INCLUDE})
    target_compile_definitions(timetable_core PRIVATE
        TT_BUILD_DLL WIN32_LEAN_AND_MEAN _WIN32_WINNT=0x0601)
    target_compile_options(timetable_core PRIVATE -finput-charset=UTF-8 -fexec-charset=UTF-8)
    target_link_libraries(timetable_core PRIVATE ws2_32 winhttp)
    if(MINGW)
        # 静态链接 MinGW 运行时，避免目标机缺 libstdc++/libgcc/winpthread
        target_link_options(timetable_core PRIVATE
            -static-libgcc -static-libstdc++ -static)
    endif()
    set_target_properties(timetable_core PROPERTIES
        PREFIX "" OUTPUT_NAME "timetable_core")
else()
    add_library(timetable_core SHARED ${TT_SOURCES})
    target_include_directories(timetable_core PUBLIC ${TT_PUBLIC_INCLUDE})
endif()
