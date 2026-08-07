CREATE TABLE IF NOT EXISTS restaurants (
    restaurant_id   BIGSERIAL PRIMARY KEY,
    name            TEXT NOT NULL,
    cuisine_type    TEXT NOT NULL,
    tags            TEXT[] NOT NULL DEFAULT '{}',
    rating          NUMERIC(3,2) NOT NULL DEFAULT 0.0 CHECK (rating >= 0 AND rating <= 5),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_restaurants_name ON restaurants (name);
CREATE INDEX IF NOT EXISTS idx_restaurants_updated_at ON restaurants (updated_at);

CREATE TABLE IF NOT EXISTS dishes (
    dish_id          BIGSERIAL PRIMARY KEY,
    restaurant_id    BIGINT NOT NULL REFERENCES restaurants (restaurant_id) ON DELETE CASCADE,
    name             TEXT NOT NULL,
    description      TEXT NOT NULL DEFAULT '',
    tags             TEXT[] NOT NULL DEFAULT '{}',
    price            NUMERIC(10,2) NOT NULL DEFAULT 0.0,
    popularity_score NUMERIC(10,4) NOT NULL DEFAULT 0.0,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_dishes_restaurant_id ON dishes (restaurant_id);
CREATE INDEX IF NOT EXISTS idx_dishes_name ON dishes (name);
CREATE INDEX IF NOT EXISTS idx_dishes_updated_at ON dishes (updated_at);

CREATE TABLE IF NOT EXISTS products (
    product_id         BIGSERIAL PRIMARY KEY,
    asin               TEXT NOT NULL UNIQUE,
    title              TEXT NOT NULL,
    description        TEXT NOT NULL DEFAULT '',
    description_indexed TEXT NOT NULL DEFAULT '',
    brand              TEXT NOT NULL DEFAULT '',
    price              NUMERIC(12,2),
    categories         TEXT[] NOT NULL DEFAULT '{}',
    category_keywords  TEXT[] NOT NULL DEFAULT '{}',
    popularity_score   NUMERIC(16,10) NOT NULL DEFAULT 0.0,
    image_url          TEXT NOT NULL DEFAULT '',
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_products_brand ON products (brand);
CREATE INDEX IF NOT EXISTS idx_products_updated_at ON products (updated_at);

CREATE TABLE IF NOT EXISTS brands (
    brand_id       BIGSERIAL PRIMARY KEY,
    brand          TEXT NOT NULL UNIQUE,
    product_count  INTEGER NOT NULL DEFAULT 0,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_brands_updated_at ON brands (updated_at);

CREATE TABLE IF NOT EXISTS audit_log (
    id         BIGSERIAL PRIMARY KEY,
    action     TEXT NOT NULL,
    entity     TEXT NOT NULL,
    entity_id  BIGINT,
    detail     JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
