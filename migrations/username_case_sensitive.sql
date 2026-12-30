USE village_milk_system;

ALTER TABLE users
    MODIFY COLUMN username VARCHAR(50)
        CHARACTER SET utf8mb4
        COLLATE utf8mb4_0900_as_cs
        NOT NULL;
