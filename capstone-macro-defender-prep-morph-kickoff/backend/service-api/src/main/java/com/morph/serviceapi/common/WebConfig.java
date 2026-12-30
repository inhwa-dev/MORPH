package com.morph.serviceapi.common;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.CorsRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

/**
 * CORS 설정.
 * 브라우저는 "다른 주소(포트 포함)에서 온 화면"이 API를 부르는 걸 기본으로 막는다.
 * 프론트 화면(예: localhost:5500)이 이 API(localhost:8080)를 부를 수 있게 허용할 주소를 적는다.
 * 기본값은 내 PC(localhost)만. 배포할 때는 환경변수 CORS_ALLOWED_ORIGIN_PATTERNS로 바꾼다.
 */
@Configuration
public class WebConfig implements WebMvcConfigurer {

    private final String[] allowedOriginPatterns;

    public WebConfig(@Value("${app.cors.allowed-origin-patterns}") String[] allowedOriginPatterns) {
        this.allowedOriginPatterns = allowedOriginPatterns;
    }

    @Override
    public void addCorsMappings(CorsRegistry registry) {
        registry.addMapping("/**")
                .allowedOriginPatterns(allowedOriginPatterns)
                .allowedMethods("GET", "POST", "PATCH");
    }
}
