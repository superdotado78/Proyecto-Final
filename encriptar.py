from werkzeug.security import generate_password_hash

password = 'jesus7437'  # tu contraseña deseada
hashed = generate_password_hash(password)
print("Contraseña encriptada:")
print(hashed)